import json
import logging
from threading import Lock
from typing import Annotated

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends
from pydantic import ValidationError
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
        try:
            return AISettings.model_validate_json(
                security.decrypt(path.read_text(encoding="ascii"))
            )
        except (InvalidToken, UnicodeError, ValidationError, json.JSONDecodeError):
            logging.getLogger(__name__).warning(
                "AI settings could not be read; using defaults"
            )
    return AISettings(
        provider=settings.ai_default_provider,
        rounding_step=settings.ai_default_rounding_step,
        concurrency=settings.ai_max_concurrency,
    )


def load_ai_settings():
    config = _read()
    for name in _keys:
        if getattr(config, name) is None:
            setattr(config, name, getattr(settings, name))
    return config


def _public(config):
    accurate = config.quality == "accurate"
    result = config.model_dump(exclude=set(_keys))
    result["gemini_model"] = (
        settings.gemini_model_accurate if accurate else settings.gemini_model_fast
    )
    result["openai_model"] = (
        settings.openai_model_accurate if accurate else settings.openai_model_fast
    )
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
        path.parent.mkdir(parents=True, exist_ok=True)
        security.private_write(path, security.encrypt(json.dumps(data)).encode("ascii"))
        return get_settings()
