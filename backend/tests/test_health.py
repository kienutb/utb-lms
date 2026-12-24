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


def test_nullable_submission_links(client):
    from app.models import Assignment, Course, PhotoBatch, Student, Submission

    with db.SessionLocal() as session:
        session.add(Course(id=1, shortname="X", fullname="Mock", source="offline"))
        session.flush()
        session.add_all(
            [
                Student(
                    id=1,
                    course_id=1,
                    mssv="2023a0001",
                    full_name="Nguyễn Văn A",
                    normalized_name="nguyễn văn a",
                ),
                Assignment(id=1, course_id=1, title="Test", source="photo_local"),
                PhotoBatch(id=1, course_id=1, title="Batch"),
            ]
        )
        session.flush()
        session.add(
            Submission(
                id=1,
                assignment_id=1,
                student_id=1,
                photo_batch_id=1,
                submission_type="photo_essay",
                status="submitted",
            )
        )
        session.flush()
        for model in (Student, PhotoBatch):
            session.delete(session.get(model, 1))
        session.commit()
        row = session.get(Submission, 1)
        assert row.student_id is None and row.photo_batch_id is None


def test_key_rotation_and_defaults(client, monkeypatch):
    from pydantic import SecretStr

    url = "/api/v1/settings/ai"
    monkeypatch.setattr(settings, "data_dir", settings.data_dir / "new")
    monkeypatch.setattr(settings, "ai_default_provider", "openai")
    monkeypatch.setattr(settings, "ai_max_concurrency", 7)
    monkeypatch.setattr(settings, "openai_model_fast", "test-model")
    monkeypatch.setattr(settings, "ai_default_rounding_step", 0.5)
    monkeypatch.setattr(
        settings, "app_secret_key", SecretStr(Fernet.generate_key().decode())
    )
    assert client.put(url, json={"gemini_api_key": "mock-secret"}).status_code == 200
    monkeypatch.setattr(
        settings, "app_secret_key", SecretStr(Fernet.generate_key().decode())
    )
    assert client.get("/api/v1/health").status_code == 200
    data = client.get(url).json()["data"]
    assert data["provider"] == "openai" and data["openai_model"] == "test-model"
    assert data["concurrency"] == 7 and data["rounding_step"] == 0.5
    assert data["gemini_api_key_masked"] is None
    assert client.put(url, json={"concurrency": 11}).status_code == 422
    assert client.put(url, json={"concurrency": 10}).json()["data"]["concurrency"] == 10


def test_exclusive_write(client):
    path = settings.data_dir / ".secret.key"
    security.private_write(path, b"first", exclusive=True)
    security.private_write(path, b"second", exclusive=True)
    assert path.read_bytes() == b"first"


@pytest.mark.parametrize("value,expected", [("0", 0), ("0.25", 0.25), ("0.5", 0.5)])
def test_rounding_env(monkeypatch, value, expected):
    from pydantic import ValidationError

    from app.config import Settings

    monkeypatch.setenv("AI_DEFAULT_ROUNDING_STEP", value)
    assert Settings(_env_file=None).ai_default_rounding_step == expected
    monkeypatch.setenv("AI_DEFAULT_ROUNDING_STEP", "0.1")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize("content", [None, "not-json", '{"concurrency":42}'])
def test_unreadable_settings(client, content, caplog):
    path = settings.data_dir / "ai.enc"
    raw = b"\xff" if content is None else security.encrypt(content).encode("ascii")
    path.write_bytes(raw)
    url = "/api/v1/settings/ai"
    assert client.get("/api/v1/health").status_code == 200
    assert client.get(url).json()["data"]["provider"] == settings.ai_default_provider
    assert path.read_bytes() == raw
    assert client.put(url, json={"concurrency": 6}).status_code == 200
    assert client.get(url).json()["data"]["concurrency"] == 6
    assert "not-json" not in caplog.text


def test_cached_sid(monkeypatch):
    calls = []

    def whoami(*args, **kwargs):
        calls.append(args)
        return b'"mock","S-1-5-21-42"'

    monkeypatch.setattr(security.subprocess, "check_output", whoami)
    monkeypatch.setattr(security.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    security._windows_user_sid.cache_clear()
    try:
        for _ in range(2):
            assert security._windows_user_sid() == "S-1-5-21-42"
        assert len(calls) == 1
    finally:
        security._windows_user_sid.cache_clear()


def test_key_without_hardlinks(client, monkeypatch):
    def unsupported(*args):
        error = OSError("Incorrect function")
        error.winerror = 1
        raise error

    monkeypatch.setattr(security.os, "link", unsupported)
    path = settings.data_dir / ".secret.key"
    encrypted = security.encrypt("mock")
    first = path.read_bytes()
    security.private_write(path, Fernet.generate_key(), exclusive=True)
    assert path.read_bytes() == first
    assert security.decrypt(encrypted) == "mock"
    assert client.put("/api/v1/settings/ai", json={"concurrency": 6}).status_code == 200
    assert load_ai_settings().concurrency == 6


def test_link_permission_error_propagates(client, monkeypatch):
    def denied(*args):
        raise PermissionError("access denied")

    monkeypatch.setattr(security.os, "link", denied)
    with pytest.raises(PermissionError):
        security.encrypt("mock")
    assert not (settings.data_dir / ".secret.key").exists()


@pytest.mark.skipif(security.os.name != "nt", reason="Windows ACL")
def test_acl_warning_names_target_only(client, monkeypatch, caplog):
    def unsupported(*args, **kwargs):
        raise OSError("private detail")

    monkeypatch.setattr(security, "_windows_user_sid", unsupported)
    path = settings.data_dir / "ai.enc"
    security.private_write(path, b"mock-private-data")
    assert "ai.enc" in caplog.text
    assert "mock-private-data" not in caplog.text
    assert "private detail" not in caplog.text
    assert str(path.parent) not in caplog.text
