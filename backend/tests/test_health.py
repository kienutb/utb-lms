from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from cryptography.fernet import Fernet, InvalidToken
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from app import db, security
from app.config import ROOT, settings
from app.main import app
from app.routers.health import load_ai_settings


@pytest.fixture
def client(monkeypatch):
    root = ROOT / "data"
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root) as folder:
        directory = Path(folder)
        monkeypatch.setattr(settings, "data_dir", directory)
        for key in ("gemini_api_key", "openai_api_key", "app_secret_key"):
            monkeypatch.setattr(settings, key, None)
        engine = db.make_engine(directory)
        monkeypatch.setattr(db, "engine", engine)
        monkeypatch.setattr(db, "SessionLocal", sessionmaker(engine))
        with TestClient(app) as http:
            yield http


def test_health(client):
    body = client.get("/api/v1/health").json()
    assert body["ok"] and body["data"]["db"] == "ok"
    assert not any(body["data"]["ai"].values())
    assert len(inspect(db.engine).get_table_names()) == 11
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    assert client.get("/api/v1/missing").json()["error"]["code"] == "NOT_FOUND"


def test_settings(client):
    url = "/api/v1/settings/ai"
    assert client.get(url).json()["data"]["provider"] == "auto"
    secret = "fake-test-api-1234"
    response = client.put(
        url,
        json={
            "gemini_api_key": secret,
            "openai_api_key": "tiny",
            "quality": "accurate",
        },
    )
    assert response.status_code == 200
    assert response.json()["data"]["gemini_model"] == "gemini-2.5-pro"
    assert client.put(url, json={"concurrency": 4}).status_code == 200
    assert load_ai_settings().gemini_api_key.get_secret_value() == secret
    assert client.get(url).json()["data"]["gemini_api_key_masked"] == "***1234"
    assert secret not in (settings.data_dir / "ai.enc").read_text()
    for res in (response, client.get(url), client.get("/api/v1/health")):
        assert secret not in res.text and "tiny" not in res.text
    assert (
        client.put(url, json={"gemini_api_key": None}).json()["data"][
            "gemini_api_key_masked"
        ]
        is None
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"provider": "fake-secret"},
        {"concurrency": 0},
        {"rounding_step": 0.1},
        {"unknown": "fake-secret"},
    ],
)
def test_validation(client, payload):
    response = client.put("/api/v1/settings/ai", json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "fake-secret" not in response.text


def test_fernet(client, monkeypatch):
    from pydantic import SecretStr

    encrypted = security.encrypt("test")
    assert security.decrypt(encrypted) == "test"
    assert (settings.data_dir / ".secret.key").exists()
    monkeypatch.setattr(
        settings, "app_secret_key", SecretStr(Fernet.generate_key().decode())
    )
    with pytest.raises(InvalidToken):
        security.decrypt(encrypted)
