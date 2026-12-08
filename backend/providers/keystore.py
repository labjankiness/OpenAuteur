"""API keys for the Showrunner LLM providers, kept in the OS keychain.

Keys go to Windows Credential Manager / macOS Keychain / Secret Service through ``keyring``.
They are never written to ``settings.json``, never logged and never sent back to the
frontend: callers only get :func:`key_info` (whether one is set and its last 4 characters).
When ``keyring`` (or a usable backend) is missing, saving fails with :class:`KeystoreError`
instead of falling back to a plain file.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

log = logging.getLogger(__name__)

# A second backend used for testing can point at its own keychain entries.
SERVICE = os.environ.get("OPENAUTEUR_KEYRING_SERVICE", "OpenAuteur")


class KeystoreError(RuntimeError):
    pass


def _keyring() -> Any:
    try:
        import keyring  # noqa: PLC0415 - optional dependency
        from keyring.backends import fail  # noqa: PLC0415
    except ImportError as exc:
        raise KeystoreError("The 'keyring' package isn't installed (pip install keyring).") from exc
    backend = keyring.get_keyring()
    if isinstance(backend, fail.Keyring):
        raise KeystoreError("No OS keychain is available to keyring on this system.")
    return keyring


def _account(provider_id: str) -> str:
    return f"llm:{provider_id}"


def get_key(provider_id: str) -> Optional[str]:
    try:
        value = _keyring().get_password(SERVICE, _account(provider_id))
    except KeystoreError:
        return None
    except Exception as exc:  # noqa: BLE001 - a keychain error must never surface the key
        log.warning("Keychain read failed for %s: %s", provider_id, type(exc).__name__)
        return None
    return value or None


def set_key(provider_id: str, key: str) -> None:
    key = key.strip()
    if not key:
        raise KeystoreError("The key is empty.")
    try:
        _keyring().set_password(SERVICE, _account(provider_id), key)
    except KeystoreError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise KeystoreError(f"The OS keychain refused the key ({type(exc).__name__}).") from exc


def delete_key(provider_id: str) -> None:
    try:
        _keyring().delete_password(SERVICE, _account(provider_id))
    except KeystoreError:
        raise
    except Exception:  # noqa: BLE001 - deleting a key that isn't there is fine
        pass


def mask(key: Optional[str]) -> Optional[str]:
    return key[-4:] if key and len(key) >= 8 else ("…" if key else None)


def key_info(provider_id: str) -> dict[str, Any]:
    """What the frontend may see about a stored key."""
    key = get_key(provider_id)
    return {"set": bool(key), "last4": mask(key)}


def available() -> tuple[bool, Optional[str]]:
    try:
        _keyring()
        return True, None
    except KeystoreError as exc:
        return False, str(exc)


def scrub(text: str, *secrets: Optional[str]) -> str:
    """Remove secrets from an error message before it is logged or returned."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "••••")
    return text
