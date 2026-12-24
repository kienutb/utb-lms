import errno
import logging
import os
import re
import subprocess
from functools import cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from cryptography.fernet import Fernet

from .config import settings

_key_lock = Lock()


@cache
def _windows_user_sid():
    identity = subprocess.check_output(
        ["whoami.exe", "/user", "/fo", "csv", "/nh"],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    sid = re.search(rb"S-1-[0-9-]+", identity)
    if not sid:
        raise OSError("User SID unavailable")
    return sid[0].decode("ascii")


def _restrict(path, *, target_name=None):
    if os.name != "nt":
        path.chmod(0o600)
        return
    try:
        account = "*" + _windows_user_sid()
        subprocess.run(
            ["icacls.exe", str(path), "/inheritance:r", "/grant:r", account + ":F"],
            check=True,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        logging.getLogger(__name__).warning(
            "Could not restrict ACL for %s", target_name or path.name
        )


def _publish_key(temp, path, content):
    try:
        os.link(temp, path)
    except FileExistsError:
        return
    except OSError as exc:
        if getattr(exc, "winerror", None) not in (1, 50) and exc.errno not in (
            errno.EOPNOTSUPP,
            errno.EINVAL,
            errno.EXDEV,
        ):
            raise
        # Virtual drives may support exclusive creation but not hard links.
        try:
            handle = path.open("xb")
        except FileExistsError:
            return
        with handle:
            _restrict(path)
            handle.write(content)


def private_write(path: Path, content: bytes, *, exclusive=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        _restrict(temp, target_name=path.name)
        temp.write_bytes(content)
        if exclusive:
            _publish_key(temp, path, content)
        else:
            temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _cipher():
    if settings.app_secret_key:
        return Fernet(settings.app_secret_key.get_secret_value())
    path = settings.data_dir / ".secret.key"
    with _key_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            private_write(path, Fernet.generate_key(), exclusive=True)
        return Fernet(path.read_bytes().strip())


def encrypt(value: str) -> str:
    return _cipher().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _cipher().decrypt(value.encode()).decode()
