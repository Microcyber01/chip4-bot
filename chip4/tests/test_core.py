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

from chip4 import hotkey, ipc, tools  # noqa: E402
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
        self.assertEqual(names, set(tools._PREPARERS))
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


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        shutil.rmtree(TMP_HOME, ignore_errors=True)
