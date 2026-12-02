"""Headless tests for the Qt-free parts of Chip4. Run: python3 -m unittest discover -s tests"""
import os
import shutil
import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TMP_HOME = tempfile.mkdtemp(prefix="chip4-test-home-")
os.environ["HOME"] = TMP_HOME

from chip4 import hotkey, ipc, memory, tools  # noqa: E402
from chip4.openai_format import (  # noqa: E402
    ToolCallAccumulator, strip_provider_extras, to_openai_messages, to_openai_tools)
from chip4.conversation import Conversation, sanitize  # noqa: E402
from chip4.db import Database  # noqa: E402
from chip4.settings import Settings  # noqa: E402


class ToolTests(unittest.TestCase):
    def test_create_and_overwrite_with_diff(self):
        plan = tools.prepare("write_file", {"path": "~/Projects/pi.py", "content": "print(3.14)\n"})
        self.assertEqual(plan.kind, "create")
        self.assertTrue(plan.needs_permission)
        self.assertFalse((Path(TMP_HOME) / "Projects").exists(), "must not touch disk before approval")
        plan.execute()
        self.assertEqual((Path(TMP_HOME) / "Projects/pi.py").read_text(), "print(3.14)\n")
        plan2 = tools.prepare("write_file", {"path": "~/Projects/pi.py", "content": "print(3.1415)\n"})
        self.assertEqual(plan2.kind, "edit")
        self.assertIn("-print(3.14)", plan2.diff)
        self.assertIn("+print(3.1415)", plan2.diff)

    def test_edit_rules(self):
        f = Path(TMP_HOME) / "a.txt"
        f.write_text("x = 1\nx = 1\n")
        with self.assertRaises(tools.ToolError):
            tools.prepare("edit_file", {"path": "a.txt", "old_str": "x = 1", "new_str": "x = 2"})
        with self.assertRaises(tools.ToolError):
            tools.prepare("edit_file", {"path": "a.txt", "old_str": "nope", "new_str": "y"})
        plan = tools.prepare("edit_file", {"path": "a.txt", "old_str": "x = 1", "new_str": "x = 2",
                                           "replace_all": True})
        f.write_text("changed behind our back\n")
        with self.assertRaises(tools.ToolError):
            plan.execute()  # stale preview must be refused

    def test_mkdir_move(self):
        tools.prepare("make_directory", {"path": "~/new/deep"}).execute()
        self.assertTrue((Path(TMP_HOME) / "new/deep").is_dir())
        (Path(TMP_HOME) / "m.txt").write_text("m")
        tools.prepare("move_path", {"source": "m.txt", "destination": "new/deep"}).execute()
        self.assertTrue((Path(TMP_HOME) / "new/deep/m.txt").exists())
        with self.assertRaises(tools.ToolError):
            tools.prepare("move_path", {"source": "ghost", "destination": "new"})

    def test_delete_is_dangerous_and_guarded(self):
        (Path(TMP_HOME) / "del.txt").write_text("bye")
        plan = tools.prepare("delete_path", {"path": "del.txt"})
        self.assertTrue(plan.dangerous and plan.confirm_text)
        self.assertTrue((Path(TMP_HOME) / "del.txt").exists())
        with self.assertRaises(tools.ToolError):
            tools.prepare("delete_path", {"path": "~"})

    def test_reads_and_sensitive(self):
        (Path(TMP_HOME) / "r.txt").write_text("hello")
        plan = tools.prepare("read_file", {"path": "r.txt"})
        self.assertFalse(plan.needs_permission)
        self.assertEqual(plan.execute(), "hello")
        self.assertTrue(tools.prepare("read_file", {"path": "r.txt"}, confirm_reads=True).needs_permission)
        self.assertTrue(tools.prepare("read_file", {"path": "~/.ssh/id_rsa"}).needs_permission)
        self.assertTrue(tools.is_sensitive(Path(TMP_HOME) / "proj/.env"))
        (Path(TMP_HOME) / "bin.dat").write_bytes(b"\0\1\2")
        with self.assertRaises(tools.ToolError):
            tools.prepare("read_file", {"path": "bin.dat"}).execute()

    def test_command_needs_permission(self):
        plan = tools.prepare("run_command", {"command": "echo hi"})
        self.assertTrue(plan.needs_permission and plan.dangerous)
        self.assertIn("hi", plan.execute())

    def test_unknown_tool(self):
        with self.assertRaises(tools.ToolError):
            tools.prepare("format_disk", {})

    def test_schemas_valid(self):
        names = {t["name"] for t in tools.TOOL_SCHEMAS}
        self.assertEqual(names, set(tools._PREPARERS) - {tools.ADMIN_TOOL_NAME, tools.SCREENSHOT_TOOL_NAME})
        for t in tools.TOOL_SCHEMAS:
            self.assertEqual(t["input_schema"]["type"], "object")


class ConversationTests(unittest.TestCase):
    def test_sanitize_drops_dangling(self):
        u = {"role": "user", "content": [{"type": "text", "text": "hi"}]}
        a = {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "x", "input": {}}]}
        self.assertEqual(sanitize([u, a]), [u])
        r = {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}
        self.assertEqual(len(sanitize([u, a, r])), 3)
        self.assertEqual(sanitize([r, u]), [u])

    def test_db_roundtrip(self):
        db = Database(":memory:")
        s = Settings(db)
        self.assertEqual(s.get("model"), "claude-sonnet-5-5")
        s.set("sounds", False)
        self.assertFalse(s.get_bool("sounds"))
        c = Conversation(db)
        c.add({"role": "user", "content": [{"type": "text", "text": "Hello Chip4"}]})
        c2 = Conversation(db)
        c2.load_latest()
        self.assertEqual(c2.messages[0]["content"][0]["text"], "Hello Chip4")
        self.assertEqual(db.list_conversations()[0][1], "Hello Chip4")


class MemoryTests(unittest.TestCase):
    @staticmethod
    def _chat(db, *texts):
        c = Conversation(db)
        for i, text in enumerate(texts):
            c.add({"role": "assistant" if i % 2 else "user", "content": [{"type": "text", "text": text}]})
        return c.id

    def test_survives_restart(self):
        path = Path(TMP_HOME) / "memory.db"
        db = Database(path)
        old = self._chat(db, "My dog is called Biscuit", "Cute name!")
        db.close()
        db = Database(path)
        self.assertIn("Biscuit", memory.digest(db))
        self.assertIn("Biscuit", memory.search(db, "dog"))
        self.assertIn("Cute name!", memory.read(db, old))
        db.close()

    def test_current_chat_excluded_and_delete_forgets(self):
        db = Database(":memory:")
        old = self._chat(db, "I like Caf\u00e9 racers")
        cur = self._chat(db, "current topic zebra")
        notes = memory.digest(db, cur)
        self.assertIn("racers", notes)
        self.assertNotIn("zebra", notes)
        self.assertIn("No earlier chat", memory.search(db, "zebra", cur))
        self.assertIn("racers", memory.search(db, "cafe", cur))  # accents ignored
        db.delete_conversation(old)
        self.assertNotIn("racers", memory.digest(db, cur))
        with self.assertRaises(tools.ToolError):
            memory.read(db, old)

    def test_tool_output_not_carried_over(self):
        db = Database(":memory:")
        c = Conversation(db)
        c.add({"role": "user", "content": [{"type": "text", "text": "read my file"}]})
        c.add({"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "read_file",
                                                 "input": {"path": "x"}}]})
        c.add({"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t",
                                            "content": "TOPSECRET"}]})
        self.assertNotIn("TOPSECRET", memory.digest(db) + memory.read(db, c.id))
        self.assertIn("No earlier chat", memory.search(db, "topsecret"))

    def test_limits_and_paging(self):
        db = Database(":memory:")
        for i in range(30):
            self._chat(db, f"topic{i} " + "x" * 500, "y" * 500)
        self.assertLessEqual(len(memory.digest(db)), len(memory.HEADER) + memory.DIGEST_CHARS + 50)
        self.assertIn("topic29", memory.digest(db))
        self.assertIn("topic0", memory.search(db, "topic0"))  # older than the digest
        long = self._chat(db, "START " + "a " * memory.READ_CHARS + "END")
        self.assertIn("END", memory.read(db, long))
        self.assertIn("START", memory.read(db, long, 1))
        with self.assertRaises(tools.ToolError):
            memory.read(db, long, 99)

    def test_tool_plans(self):
        db = Database(":memory:")
        cid = self._chat(db, "remember the blue bike")
        plan = memory.prepare(db, "search_chats", {"query": "bike"})
        self.assertFalse(plan.needs_permission)
        self.assertIn("blue bike", plan.execute())
        self.assertIn("blue bike", memory.prepare(db, "read_chat", {"chat_id": str(cid)}).execute())
        for name, args in (("search_chats", {}), ("read_chat", {"chat_id": "abc"})):
            with self.assertRaises(tools.ToolError):
                memory.prepare(db, name, args)
        self.assertFalse(memory.TOOL_NAMES & {s["name"] for s in tools.TOOL_SCHEMAS})
        self.assertEqual(len(to_openai_tools(memory.TOOL_SCHEMAS)), 2)
        self.assertTrue(Settings(db).get_bool("memory"))


class OpenAIFormatTests(unittest.TestCase):
    def test_roundtrip_messages(self):
        msgs = [
            {"role": "user", "content": [{"type": "text", "text": "make a folder"}]},
            {"role": "assistant", "content": [
                {"type": "text", "text": "ok"},
                {"type": "tool_use", "id": "t1", "name": "make_directory", "input": {"path": "~/x"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "Created"}]},
        ]
        out = to_openai_messages("sys", msgs)
        self.assertEqual([m["role"] for m in out], ["system", "user", "assistant", "tool"])
        self.assertEqual(out[2]["tool_calls"][0]["function"]["name"], "make_directory")
        self.assertEqual(out[3]["tool_call_id"], "t1")

    def test_tools_and_accumulator(self):
        self.assertEqual(len(to_openai_tools(tools.TOOL_SCHEMAS)), len(tools.TOOL_SCHEMAS))
        acc = ToolCallAccumulator()
        acc.feed({"index": 0, "id": "a", "function": {"name": "read_file", "arguments": '{"pa'}})
        acc.feed({"index": 0, "function": {"arguments": 'th": "x"}'}})
        acc.feed({"index": 0, "id": "b", "function": {"name": "list_directory", "arguments": "{}"}})
        blocks = acc.finish()
        self.assertEqual([b["name"] for b in blocks], ["read_file", "list_directory"])
        self.assertEqual(blocks[0]["input"], {"path": "x"})


class GeminiSignatureTests(unittest.TestCase):
    SIG = {"google": {"thought_signature": "abc123"}}

    def test_signature_kept_and_resent(self):
        acc = ToolCallAccumulator()
        acc.feed({"index": 0, "id": "a", "function": {"name": "read_file", "arguments": "{}"},
                  "extra_content": self.SIG})
        block = acc.finish()[0]
        self.assertEqual(block["extra_content"], self.SIG)
        msgs = [{"role": "user", "content": [{"type": "text", "text": "hi"}]},
                {"role": "assistant", "content": [block]}]
        sent = to_openai_messages("s", msgs, gemini=True)[2]["tool_calls"][0]
        self.assertEqual(sent["extra_content"], self.SIG)

    def test_dummy_for_old_gemini_history_only(self):
        old = {"role": "assistant", "content": [{"type": "tool_use", "id": "x", "name": "n", "input": {}}]}
        self.assertIn("extra_content", to_openai_messages("s", [old], gemini=True)[1]["tool_calls"][0])
        self.assertNotIn("extra_content", to_openai_messages("s", [old], gemini=False)[1]["tool_calls"][0])

    def test_strip_for_claude(self):
        m = [{"role": "assistant", "content": [{"type": "tool_use", "id": "x", "name": "n", "input": {},
                                                "extra_content": self.SIG}]}]
        self.assertNotIn("extra_content", strip_provider_extras(m)[0]["content"][0])
        self.assertIn("extra_content", m[0]["content"][0])  # original untouched


class IpcTests(unittest.TestCase):
    def test_send(self):
        path = os.path.join(TMP_HOME, "t.sock")
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(path)
        srv.listen(1)
        got = []

        def serve():
            conn, _ = srv.accept()
            got.append(conn.recv(64))
            conn.sendall(b"ok\n")
            conn.close()

        t = threading.Thread(target=serve)
        t.start()
        self.assertTrue(ipc.send("toggle", path=path))
        t.join()
        srv.close()
        self.assertEqual(got, [b"toggle\n"])
        self.assertFalse(ipc.send("toggle", path=os.path.join(TMP_HOME, "none.sock")))


class HotkeyTests(unittest.TestCase):
    def test_parse_and_format(self):
        self.assertEqual(hotkey.split("win+c"), (["Win"], "C"))
        self.assertEqual(hotkey.normalize("alt+ctrl+f5"), "Ctrl+Alt+F5")
        self.assertEqual(hotkey.parse("Win+C"), (0x8, ord("C")))
        self.assertEqual(hotkey.parse("Ctrl+Alt+Space"), (0x3, 0x20))
        self.assertEqual(hotkey.parse("Shift+F1"), (0x4, 0x70))
        self.assertEqual(hotkey.format_shortcut(["Win", "Ctrl"], "K"), "Ctrl+Win+K")

    def test_invalid(self):
        for bad in ("C", "", "Banana+C", "Ctrl+", "Ctrl+Enter"):
            with self.assertRaises(ValueError):
                hotkey.split(bad)


class IpcTcpTests(unittest.TestCase):
    """Windows-style IPC (loopback TCP + token), exercised on any OS."""

    def _server(self, token, got):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)

        def serve():
            conn, _ = srv.accept()
            line = conn.recv(256).decode().strip()
            given, _, cmd = line.partition(" ")
            if given == token:
                got.append(cmd)
            conn.sendall(b"ok\n")
            conn.close()

        t = threading.Thread(target=serve)
        t.start()
        return srv, t

    def test_tcp_roundtrip_and_stale(self):
        info = os.path.join(TMP_HOME, "ipc.json")
        got = []
        srv, t = self._server("secret", got)
        with open(info, "w") as fh:
            json.dump({"port": srv.getsockname()[1], "token": "secret"}, fh)
        self.assertTrue(ipc._send_tcp("toggle", 2.0, info))
        t.join()
        srv.close()
        self.assertEqual(got, ["toggle"])
        self.assertFalse(ipc._send_tcp("toggle", 0.5, info))                      # nobody listening
        self.assertFalse(ipc._send_tcp("toggle", 0.5, os.path.join(TMP_HOME, "missing.json")))



class AdminAndThemeTests(unittest.TestCase):
    def setUp(self):
        import stat  # noqa: F401
        self.bin = os.path.join(TMP_HOME, "fakebin")
        os.makedirs(self.bin, exist_ok=True)
        fake = os.path.join(self.bin, "sudo")
        with open(fake, "w") as fh:  # records its arguments instead of using root
            fh.write('#!/bin/sh\necho "SUDO_ASKPASS=$SUDO_ASKPASS ARGS: $@"\n')
        os.chmod(fake, 0o755)
        self._path = os.environ["PATH"]
        os.environ["PATH"] = self.bin + os.pathsep + self._path

    def tearDown(self):
        os.environ["PATH"] = self._path

    def test_admin_plan_and_execution(self):
        if not sys.platform.startswith("linux"):
            self.skipTest("Linux only")
        plan = tools.prepare("run_admin_command", {"command": "sudo apt-get update"})
        self.assertEqual((plan.kind, plan.deny_label, plan.needs_permission, plan.dangerous),
                         ("admin", "Reject", True, True))
        self.assertIn("apt-get update", plan.detail)
        self.assertFalse(plan.confirm_text)
        out = plan.execute()
        self.assertIn("-A -k -- bash -c apt-get update", out)       # sudo asks every time, via askpass
        self.assertIn("askpass.sh", out)
        log = open(os.path.join(TMP_HOME, ".local/share/chip4/admin.log")).read()
        self.assertIn("EXECUTING | apt-get update", log)
        self.assertIn("RESULT | apt-get update | exit 0", log)
        self.assertEqual(oct(os.stat(os.path.join(TMP_HOME, ".local/share/chip4/admin.log")).st_mode)[-3:], "600")

    def test_destructive_needs_extra_confirmation(self):
        plan = tools.prepare("run_admin_command", {"command": "apt-get purge -y nginx"})
        self.assertTrue(plan.confirm_text and plan.second_confirm)
        self.assertIn("removes software", plan.detail)
        self.assertTrue(tools.prepare("run_admin_command", {"command": "rm -rf /var/cache/x"}).second_confirm)

    def test_forbidden_and_protected(self):
        for bad in ("echo 'u ALL=(ALL) NOPASSWD: ALL' >> /etc/sudoers", "visudo", "pkexec ls", "rm -rf /",
                    "rm -rf /*", "usermod -aG sudo me", "cat x > /etc/pam.d/sudo",
                    "sed -i s/a/b/ ~/.local/share/chip4/chip4.db"):
            with self.assertRaises(tools.ToolError, msg=bad):
                tools.prepare("run_admin_command", {"command": bad})
        with self.assertRaises(tools.ToolError):
            tools.prepare("write_file", {"path": "~/.local/share/chip4/chip4.db", "content": "x"})
        with self.assertRaises(tools.ToolError):
            tools.prepare("edit_file", {"path": str(tools.APP_ROOT / "chip4" / "tools.py"), "old_str": "a", "new_str": "b"})
        with self.assertRaises(tools.ToolError):
            tools.prepare("move_path", {"source": "a.txt", "destination": "~/.local/share/chip4/x"})

    def test_plain_command_cannot_use_sudo(self):
        for cmd in ("sudo ls", "echo hi && sudo rm x", "FOO=1 sudo ls", "su -c ls", "pkexec id"):
            with self.assertRaises(tools.ToolError, msg=cmd):
                tools.prepare("run_command", {"command": cmd})
        tools.prepare("run_command", {"command": "echo summary of results"})  # 'su' inside words is fine

    def test_theme_and_name(self):
        from chip4 import style
        db = Database(":memory:")
        s = Settings(db)
        self.assertEqual((s.app_name(), s.theme_color()), ("Chip4", "#19e6d0"))
        self.assertIs(style.build_qss("#19e6d0"), style.APP_QSS)           # default look is untouched
        s.set("app_name", "  My \x07 Robot  "); s.set("theme_color", "ff5500")
        self.assertEqual((s.app_name(), s.theme_color()), ("My Robot", "#ff5500"))
        s.set("theme_color", "nope")
        self.assertEqual(s.theme_color(), "#19e6d0")
        for c in ("#ff0000", "#202020", "#ffffff", "#000000", "#7a3cff"):
            qss = style.build_qss(c)
            acc = style.effective_accent(c)
            self.assertGreaterEqual(style._contrast(style._to_rgb(acc), style._PANEL), 4.5, c)
            self.assertIn(acc, qss)
            self.assertNotIn("#19e6d0", qss)
            self.assertNotIn("25, 230, 208", qss)
            self.assertIn(f"selection-color: {style._on(acc)};", qss)
        self.assertEqual(style.normalize_hex("#ABC"), "#aabbcc")
        self.assertIsNone(style.normalize_hex("12345"))



class ScreenshotTests(unittest.TestCase):
    IMG = tools.ImageResult("Screenshot (10x10).", "image/jpeg", "QUJD")

    def test_plan_asks_permission(self):
        plan = tools.prepare("screenshot", {})
        self.assertTrue(plan.needs_permission and not plan.dangerous)
        self.assertIn("not kept in your chat history", plan.detail)
        with self.assertRaises(tools.ToolError):
            plan.execute()  # must be captured by the UI after approval
        self.assertEqual(tools.SCREENSHOT_SCHEMA["name"], "screenshot")

    def test_claude_blocks_and_history(self):
        from chip4.openai_format import persistable_message
        content = tools.image_blocks(self.IMG)
        self.assertEqual(content[0]["source"]["data"], "QUJD")
        msg = {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": content}]}
        kept = persistable_message(msg)
        self.assertNotIn("QUJD", json.dumps(kept))                     # picture never stored or resent
        self.assertIn("not kept", kept["content"][0]["content"])
        self.assertIn("QUJD", json.dumps(msg))                          # original untouched

    def test_openai_image_message(self):
        msg = {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t",
                                            "content": tools.image_blocks(self.IMG)}]}
        out = to_openai_messages("s", [msg])
        self.assertEqual([m["role"] for m in out], ["system", "tool", "user"])
        self.assertIn("attached", out[1]["content"])
        self.assertTrue(out[2]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,QUJD"))



class MemoryNotesTests(unittest.TestCase):
    def setUp(self):
        from chip4 import memory
        self.m, self.db = memory, Database(":memory:")

    def run_tool(self, name, **args):
        plan = self.m.prepare(self.db, name, args)
        self.assertFalse(plan.needs_permission)
        return plan.execute()

    def test_remember_dedupe_update_forget(self):
        self.assertIn("Saved note 1", self.run_tool("remember", text="Prefers short answers", kind="preference"))
        self.assertIn("Already", self.run_tool("remember", text="prefers SHORT answers"))
        self.assertIn("Updated note 1", self.run_tool("remember", text="Prefers short answers in Portuguese"))
        self.assertEqual(len(self.db.list_facts()), 1)
        self.assertEqual(self.db.list_facts()[0]["text"], "Prefers short answers in Portuguese")
        self.assertIn("Forgot", self.run_tool("forget_memory", id=1))
        with self.assertRaises(tools.ToolError):
            self.m.prepare(self.db, "forget_memory", {"id": 1})

    def test_refuses_secrets_and_long(self):
        for bad in ("my key is AIza" + "x" * 30, "password: hunter2", "x" * 300, "   "):
            with self.assertRaises(tools.ToolError, msg=bad):
                self.m.prepare(self.db, "remember", {"text": bad})

    def test_confirm_option(self):
        self.assertTrue(self.m.prepare(self.db, "remember", {"text": "likes tea"}, None, True).needs_permission)

    def test_relevance_selection(self):
        for i in range(20):
            self.db.add_fact(f"Unrelated trivia number {i} about gardening", "other")
        self.db.add_fact("Works on a Python project called Zebra", "project")
        self.db.add_fact("Always answer in European Portuguese", "preference")
        self.db.add_fact("Lives in the Azores", "profile", pinned=True)
        block = self.m.facts_block(self.db, self.m._terms("help me with my python project"))
        self.assertIn("Zebra", block)             # matches the message
        self.assertIn("European Portuguese", block)  # preferences always included
        self.assertIn("Azores", block)            # pinned always included
        self.assertLess(block.count("gardening"), 3)
        self.assertLessEqual(len(block), self.m.FACT_CHARS + 200)

    def test_digest_uses_query(self):
        c = Conversation(self.db)
        c.add({"role": "user", "content": [{"type": "text", "text": "My dog is called Biscuit"}]})
        c.add({"role": "assistant", "content": [{"type": "text", "text": "Cute name!"}]})
        c2 = Conversation(self.db)
        c2.add({"role": "user", "content": [{"type": "text", "text": "Something else entirely"}]})
        d = self.m.digest(self.db, c2.id, "what was my dog called?")
        self.assertIn("Biscuit", d)
        self.assertIn("remember", d)
        self.assertNotIn("Something else entirely", d.split("Recent chats")[0])
        self.assertIn("Biscuit", self.m.digest(self.db, c2.id))   # no message: recent chats digest
        self.assertNotIn("remember saves", self.m.digest(self.db, None, "dog", facts=False))
        self.db.delete_all_conversations()
        self.assertEqual(self.db.list_conversations(), [])


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        shutil.rmtree(TMP_HOME, ignore_errors=True)
