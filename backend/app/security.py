from threading import Lock

from cryptography.fernet import Fernet

from .config import settings

_key_lock = Lock()


def _cipher():
    if settings.app_secret_key:
        return Fernet(settings.app_secret_key.get_secret_value())
    path = settings.data_dir / ".secret.key"
    with _key_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            with path.open("xb") as handle:
                handle.write(Fernet.generate_key())
        return Fernet(path.read_bytes().strip())


def encrypt(value: str) -> str:
    return _cipher().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _cipher().decrypt(value.encode()).decode()
