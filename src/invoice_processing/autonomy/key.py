"""The per-install key for action digests, kept outside the audit directory."""

import os
import re
import secrets
from pathlib import Path

_KEY_TEXT = re.compile(r"[0-9a-f]{64}")


def load_or_create_digest_key(path: Path) -> bytes:
    """Read the 256-bit digest key, creating it on first use.

    Keep the file out of version control and away from agent tools. The file is created whole
    (written aside, then linked into place) with owner-only permissions on POSIX; on Windows it
    inherits the folder's ACL. A file that is not exactly 64 hex characters is refused rather than
    used as a weak key: delete it to create a new key, and make pending requests again.
    """
    if not path.exists():
        _create(path)
    text = path.read_text(encoding="ascii").strip()
    if not _KEY_TEXT.fullmatch(text):
        raise ValueError(f"{path} is not a 64-character hex key; delete it to create a new one")
    return bytes.fromhex(text)


def _create(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_name(f"{path.name}.{secrets.token_hex(8)}.tmp")
    descriptor = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as handle:
            handle.write(secrets.token_hex(32))
        os.link(staging, path)
    except FileExistsError:
        pass  # another process created it first; use theirs
    finally:
        staging.unlink(missing_ok=True)
