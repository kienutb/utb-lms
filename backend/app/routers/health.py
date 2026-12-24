import json
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import __version__, security
from ..config import settings
from ..db import get_db
from ..schemas import AISettings, ApiResponse

router = APIRouter()
_lock = Lock()
_keys = ("gemini_api_key", "openai_api_key")


def _read():
    path = settings.data_dir / "ai.enc"
    if path.exists():
        return AISettings.model_validate_json(
            security.decrypt(path.read_text(encoding="ascii"))
        )
    return AISettings()


def load_ai_settings():
    config = _read()
    for name in _keys:
        if getattr(config, name) is None:
            setattr(config, name, getattr(settings, name))
    return config


def _public(config):
    accurate = config.quality == "accurate"
    result = config.model_dump(exclude=set(_keys))
    result["gemini_model"] = "gemini-2.5-pro" if accurate else "gemini-2.5-flash"
    result["openai_model"] = "gpt-4o" if accurate else "gpt-4o-mini"
    for name in _keys:
        secret = getattr(config, name)
        value = secret.get_secret_value() if secret else ""
        result[name + "_masked"] = (
            ("***" + value[-4:] if len(value) > 8 else "***") if value else None
        )
    return result


@router.get("/health")
def health(db: Annotated[Session, Depends(get_db)]) -> ApiResponse[dict]:
    db.execute(text("SELECT 1"))
    config = load_ai_settings()
    return ApiResponse(
        data={
            "status": "ok",
            "db": "ok",
            "version": __version__,
            "ai": {"has_" + key: bool(getattr(config, key)) for key in _keys},
        }
    )


@router.get("/settings/ai")
def get_settings() -> ApiResponse[dict]:
    return ApiResponse(data=_public(load_ai_settings()))


@router.put("/settings/ai")
def update_settings(update: AISettings) -> ApiResponse[dict]:
    with _lock:
        config = _read().model_copy(update=update.model_dump(exclude_unset=True))
        data = config.model_dump(exclude=set(_keys))
        for key in _keys:
            secret = getattr(config, key)
            if secret:
                data[key] = secret.get_secret_value()
        path = settings.data_dir / "ai.enc"
        temp = path.with_suffix(".tmp")
        temp.write_text(security.encrypt(json.dumps(data)), encoding="ascii")
        temp.replace(path)
        return get_settings()
