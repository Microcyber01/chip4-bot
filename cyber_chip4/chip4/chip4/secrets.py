"""API key storage using the Ubuntu Secret Service (GNOME Keyring) via `keyring`."""
from __future__ import annotations

import os

SERVICE = "chip4"
ACCOUNT = "anthropic-api-key"            # Claude
OA_ACCOUNT = "openai-compatible-key"     # free / other providers


class SecretError(Exception):
    pass


def _keyring():
    try:
        import keyring  # noqa: WPS433
        return keyring
    except ImportError as exc:  # pragma: no cover
        raise SecretError("The 'keyring' package is not installed.") from exc


def get_api_key(account: str = ACCOUNT, env_fallback: bool = True) -> str | None:
    """Return the stored key. For Claude, ANTHROPIC_API_KEY in the environment is a fallback."""
    kr = _keyring()
    env = os.environ.get("ANTHROPIC_API_KEY") if env_fallback else None
    try:
        key = kr.get_password(SERVICE, account)
    except Exception as exc:  # keyring raises many backend-specific errors
        key = None
        if not env:
            raise SecretError(
                f"Could not read the system keyring ({exc}). Is GNOME Keyring unlocked?"
            ) from exc
    return key or env or None


def set_api_key(key: str, account: str = ACCOUNT) -> None:
    try:
        _keyring().set_password(SERVICE, account, key.strip())
    except Exception as exc:
        raise SecretError(f"Could not save the key to the system keyring: {exc}") from exc


def delete_api_key(account: str = ACCOUNT) -> None:
    try:
        _keyring().delete_password(SERVICE, account)
    except Exception:
        pass


def has_stored_key(account: str = ACCOUNT) -> bool:
    try:
        return bool(_keyring().get_password(SERVICE, account))
    except Exception:
        return False
