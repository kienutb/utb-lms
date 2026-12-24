import ctypes
import json
import os
from threading import Barrier, Event, Thread
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import db
from app.config import settings
from app.main import app
from app.models import (
    AIGradeResult,
    Assignment,
    Course,
    GradeSyncLog,
    Rubric,
    Student,
    Submission,
    SubmissionFile,
)
from app.routers import grading
from app.schemas import AISettings
from app.services.ai_providers import gemini, openai_client
from app.services.ai_providers.base import OCR
from app.services.job_manager import JobManager

API = "/api/v1"
LIST = API + "/assignments/1/submissions"
GRADE = API + "/submissions/1/grade-ai"
BATCH = API + "/assignments/1/grade-ai-batch"
FILE = API + "/submissions/1/files/1"
EDIT = API + "/grades/1"
CRITERIA = [
    {"criterion_id": "c1", "title": "Mock", "description": "Mock", "max_score": 10}
]


def generate(**kwargs):
    if kwargs["config"].response_schema is OCR:
        data = {
            "ocr_text": "test",
            "detected_student_name": None,
            "detected_mssv": "2023a0001",
            "illegible_warnings": [],
        }
    else:
        data = {
            "criteria_scores": [
                {"criterion_id": "c1", "score": 7.62, "reasoning": "Mock"}
            ],
            "confidence": 0.9,
            "feedback_vi": "Tốt",
            "improvement_suggestions": ["Mock"],
        }
    return NS(
        text=json.dumps(data),
        usage_metadata=NS(prompt_token_count=10, candidates_token_count=4),
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = db.make_engine(tmp_path)
    db.Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(db, "SessionLocal", factory)
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(
        grading,
        "load_ai_settings",
        lambda: AISettings(gemini_api_key="mock", concurrency=2),
    )
    google = MagicMock()
    sdk = google.return_value.__enter__.return_value.models.generate_content
    sdk.side_effect = generate
    monkeypatch.setattr(gemini.genai, "Client", google)
    monkeypatch.setattr(openai_client, "OpenAI", MagicMock())
    cache = tmp_path / "submissions" / "lms" / "ab"
    cache.mkdir(parents=True)
    path = cache / ("ab" * 32)
    path.write_bytes(b"MOV A, B")
    with factory.begin() as session:
        session.add(Course(id=1, source="lms", shortname="mock", fullname="mock"))
        session.flush()
        for i in (1, 2):
            session.add(
                Assignment(
                    id=i, course_id=1, title="Mock", source="lms", active_rubric_id=i
                )
            )
        session.add(
            Student(
                id=1,
                course_id=1,
                mssv="2023a0001",
                full_name="Nguyễn Văn A",
                normalized_name="mock",
            )
        )
        session.flush()
        for i in (1, 2):
            session.add(
                Rubric(
                    id=i,
                    assignment_id=i,
                    name="Mock",
                    rounding_step=0.5,
                    criteria_json=json.dumps(CRITERIA),
                    sample_answer="sample",
                    prompt_instructions="instructions",
                )
            )
        for i, status in enumerate(
            ["submitted", "late", "missing", "submitted", "submitted"], 1
        ):
            session.add(
                Submission(
                    id=i,
                    assignment_id=2 if i == 5 else 1,
                    student_id=1 if i == 1 else None,
                    status=status,
                    submission_type="mixed",
                    onlinetext_html="<p>abc</p><script>hidden</script>",
                    grade_status="approved" if i == 4 else "ungraded",
                )
            )
        session.flush()
        session.add(
            SubmissionFile(
                id=1,
                submission_id=1,
                original_filename="code.asm",
                local_path=str(path),
                source_url="https://mock.invalid/?token=secret",
            )
        )
    try:
        yield NS(client=TestClient(app), db=factory, path=path, sdk=sdk)
    finally:
        engine.dispose()


def test_draft_and_review(env):
    client = env.client
    result = client.post(
        GRADE, json={"quality": "accurate", "rounding_step": 0}
    ).json()["data"]
    assert (
        result["rounded_total"] == 7.62 and result["token_usage"]["input_tokens"] == 20
    )
    first, second = env.sdk.call_args_list
    prompt = first.kwargs["contents"][0]
    assert "abc" in prompt and "MOV A, B" in prompt and "hidden" not in prompt
    assert first.kwargs["model"] == settings.gemini_model_accurate
    assert (
        "instructions" in second.kwargs["contents"][0]
        and "sample" in second.kwargs["contents"][0]
    )
    response = client.get(LIST)
    assert "secret" not in response.text and "local_path" not in response.text
    row = response.json()["data"][0]
    assert row["grade_status"] == "ai_draft" and row["final_grade"] is None
    assert row["student"]["mssv"] == "2023a0001" and row["latest_ai_result"] == result
    assert row["files"][0]["source_url"] is None
    edit = client.patch(
        EDIT,
        json={
            "criteria_scores": [{"criterion_id": "c1", "score": 8.3}],
            "final_feedback": "OK",
            "override_note": "test",
        },
    ).json()["data"]
    assert (
        edit["raw_total"] == 8.3 and edit["final_grade"] == 8.5 and edit["is_override"]
    )
    assert edit["grade_status"] == "ai_draft"
    approved = client.patch(EDIT, json={"approve": True, "final_grade": 0}).json()[
        "data"
    ]
    assert (
        approved["grade_status"] == "approved"
        and approved["final_feedback"] == "OK"
        and approved["final_grade"] == 0
    )
    assert client.post(GRADE, json={}).status_code == 409
    assert (
        client.patch(EDIT, json={"approve": False}).json()["data"]["grade_status"]
        == "ai_draft"
    )
    with env.db() as session:
        assert session.scalar(select(GradeSyncLog)) is None


@pytest.mark.parametrize(
    "payload",
    [
        {"final_grade": 11},
        {"final_grade": True},
        {"approve": "true"},
        {"criteria_scores": [{"criterion_id": "c2", "score": 0}]},
        {"criteria_scores": [{"criterion_id": "c1", "score": 11}]},
        {},
    ],
)
def test_invalid_edit(env, payload):
    assert env.client.post(GRADE, json={}).status_code == 200
    assert env.client.patch(EDIT, json=payload).status_code == 422
    with env.db() as session:
        assert session.get(Submission, 1).grade_status == "ai_draft"


def test_stale_result(env):
    for _ in range(2):
        assert env.client.post(GRADE, json={}).status_code == 200
    assert env.client.patch(EDIT, json={"approve": True}).status_code == 409
    with env.db.begin() as session:
        session.get(Submission, 1).grade_status = "ungraded"
    assert env.client.get(LIST).json()["data"][0]["latest_ai_result"] is None
    assert (
        env.client.patch(API + "/grades/2", json={"approve": True}).status_code == 409
    )


def test_files(env):
    assert env.client.get(FILE).content == env.path.read_bytes()
    assert env.client.get(FILE + "?variant=preprocessed").status_code == 404
    assert env.client.get(API + "/submissions/2/files/1").status_code == 404
    Image.new("RGB", (32, 32)).save(env.path, format="PNG")
    with env.db.begin() as session:
        session.get(SubmissionFile, 1).original_filename = "ảnh.PNG"
    assert env.client.post(GRADE, json={}).status_code == 200
    assert (
        env.sdk.call_args_list[0].kwargs["contents"][1].inline_data.mime_type
        == "image/png"
    )
    preview = env.client.get(FILE + "?variant=preprocessed")
    assert preview.content.startswith(b"\x89PNG")
    assert preview.headers["content-type"] == "image/png"
    assert preview.headers["content-disposition"].startswith("inline;")
    assert preview.headers["x-content-type-options"] == "nosniff"
    assert preview.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "name,hint,media",
    [
        ("mock.PDF", None, "application/pdf"),
        ("mock.png", None, "image/png"),
        ("mock.jpg", None, "image/jpeg"),
        ("mock.jpeg", None, "image/jpeg"),
        ("mock.webp", None, "image/webp"),
        ("mock", "application/pdf", "application/pdf"),
        ("mock.html", "image/png", None),
        ("mock.svg", "image/svg+xml", None),
        ("mock.docx", None, None),
        ("mock.zip", None, None),
        ("mock", "text/html", None),
    ],
)
def test_original_response(env, name, hint, media):
    with env.db.begin() as session:
        item = session.get(SubmissionFile, 1)
        item.original_filename = name
        item.mime_type = hint
    response = env.client.get(FILE)
    assert response.status_code == 200
    assert response.headers["content-type"] == (media or "application/octet-stream")
    assert response.headers["content-disposition"].startswith(
        "inline;" if media else "attachment;"
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.skipif(os.name != "nt", reason="Windows 8.3")
def test_short_cache_path(env, monkeypatch):
    base = settings.data_dir / "Đường dẫn Unicode dài"
    path = base / "submissions" / "bài làm mẫu.txt"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"mock")
    monkeypatch.setattr(settings, "data_dir", base)
    buf = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, len(buf))
    if not length or buf.value == str(path):
        pytest.skip("No short name on this volume")
    with env.db.begin() as session:
        session.get(SubmissionFile, 1).local_path = buf.value
    assert env.client.get(FILE).content == b"mock"


def test_cache_raw_checks(env):
    for unsafe in (
        env.path.parent / ".." / env.path.parent.name / env.path.name,
        str(env.path) + ":stream",
    ):
        with pytest.raises(grading.HTTPException) as exc:
            grading.cache_path(unsafe, output=True)
        assert exc.value.status_code == 404


@pytest.mark.skipif(os.name != "nt", reason="Windows junction")
def test_cache_junction_within_root(env):
    import _winapi

    link = env.path.parent.parent / "junction"
    _winapi.CreateJunction(str(env.path.parent), str(link))
    assert link.is_junction()
    with pytest.raises(grading.HTTPException) as exc:
        grading.cache_path(link / env.path.name)
    assert exc.value.status_code == 404


def test_cache_symlink_within_root(env):
    link = env.path.parent.parent / "alias"
    try:
        link.symlink_to(env.path.parent, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks unavailable")
    with pytest.raises(grading.HTTPException) as exc:
        grading.cache_path(link / env.path.name)
    assert exc.value.status_code == 404


@pytest.mark.parametrize("variant", ["original", "preprocessed"])
def test_traversal(env, variant):
    outside = settings.data_dir / "ai.enc"
    outside.write_text("secret", encoding="utf8")
    unsafe = settings.data_dir / "submissions" / ".." / "ai.enc"
    with env.db.begin() as session:
        item = session.get(SubmissionFile, 1)
        item.local_path = str(unsafe)
        item.preprocessed_path = str(outside)
    response = env.client.get(FILE, params={"variant": variant})
    assert response.status_code == 404 and "secret" not in response.text
    assert env.client.post(GRADE, json={}).status_code == 404
    env.sdk.assert_not_called()


def test_batch(env):
    assert env.client.post(BATCH, json={"submission_ids": [1, 5]}).status_code == 422
    assert env.client.post(BATCH, json={"submission_ids": [1, 1]}).status_code == 422

    def start():
        key = env.client.post(BATCH, json={"only_ungraded": True}).json()["data"][
            "job_id"
        ]
        return env.client.get(API + "/jobs/" + key).json()["data"]

    job = start()
    assert (
        job["status"] == "completed"
        and job["total"] == job["done"] == 2
        and not job["errors"]
    )
    assert start()["total"] == 0
    assert env.client.get(API + "/jobs/absent").status_code == 404
    with env.db() as session:
        assert session.get(Submission, 4).grade_status == "approved"
        assert session.get(Submission, 3).grade_status == "ungraded"
        assert session.get(Submission, 2).grade_status == "ai_draft"


def test_partial_failure(env):
    env.path.unlink()
    key = env.client.post(BATCH, json={}).json()["data"]["job_id"]
    status = env.client.get(API + "/jobs/" + key).json()["data"]
    assert (
        status["done"] == 2
        and status["failed"] == 1
        and status["errors"][0]["submission_id"] == 1
    )
    assert str(env.path) not in str(status)


def test_progress():
    manager = JobManager()
    key = manager.create(2)
    paused, resume = Event(), Event()

    def worker(i):
        if i == 2:
            paused.set()
            resume.wait(5)

    thread = Thread(target=manager.run, args=(key, [1, 2], worker, 1))
    thread.start()
    try:
        assert paused.wait(5)
        assert manager.get(key)["status"] == "running"
    finally:
        resume.set()
        thread.join(5)
    assert manager.get(key)["done"] == 2


def test_validation(env):
    assert env.client.post(GRADE, json={"rubric_id": 2}).status_code == 422
    assert env.client.post(GRADE, json={"rounding_step": 0.1}).status_code == 422
    assert env.client.post(API + "/submissions/3/grade-ai", json={}).status_code == 409
    assert (
        env.client.post(GRADE, json={"provider": "openai"}).json()["error"]["code"]
        == "AI_KEY_MISSING"
    )
    env.sdk.assert_not_called()


def test_provider_error(env):
    env.sdk.side_effect = ValueError("secret")
    response = env.client.post(GRADE, json={})
    assert response.status_code == 502 and "secret" not in response.text
    with env.db() as session:
        assert session.scalar(select(AIGradeResult)) is None


def test_changed_during_grading(env):
    def concurrent(**kwargs):
        if kwargs["config"].response_schema is OCR:
            with env.db.begin() as session:
                session.get(Submission, 1).onlinetext_html = "changed"
        return generate(**kwargs)

    env.sdk.side_effect = concurrent
    assert env.client.post(GRADE, json={}).status_code == 409
    with env.db() as session:
        assert session.scalar(select(AIGradeResult)) is None
        assert session.get(Submission, 1).onlinetext_html == "changed"


def test_zip_submission(env):
    with ZipFile(env.path, "w") as archive:
        archive.writestr("__MACOSX/._demo.asm", "ignored metadata")
        archive.writestr("src/.DS_Store", "ignored metadata")
        archive.writestr("Thumbs.db", "ignored metadata")
        archive.writestr("src/demo.asm", "MOV R1, R2")
    with env.db.begin() as session:
        session.get(SubmissionFile, 1).original_filename = "mock.zip"
    assert env.client.post(GRADE, json={}).status_code == 200
    assert "MOV R1, R2" in env.sdk.call_args_list[0].kwargs["contents"][0]
    assert "ignored metadata" not in env.sdk.call_args_list[0].kwargs["contents"][0]


@pytest.mark.parametrize("member", [None, "nested.ZIP", "data.bin"])
def test_unreadable_zip(env, member):
    with ZipFile(env.path, "w") as archive:
        archive.writestr(".DS_Store", "ignored")
        if member:
            archive.writestr("src/demo.asm", "MOV A, B")
            archive.writestr(member, "bad")
    with env.db.begin() as session:
        session.get(SubmissionFile, 1).original_filename = "mock.zip"
        session.get(Submission, 1).onlinetext_html = None
    assert env.client.post(GRADE, json={}).status_code == 422
    env.sdk.assert_not_called()


def test_parallel_batch_writes(env):
    keys = list(range(10, 22))
    with env.db.begin() as session:
        for key in keys:
            session.add(
                Submission(
                    id=key,
                    assignment_id=1,
                    status="submitted",
                    submission_type="onlinetext",
                    onlinetext_html="mock",
                )
            )
    barrier = Barrier(2, timeout=5)

    def parallel(**kwargs):
        if kwargs["config"].response_schema is OCR:
            barrier.wait()
        return generate(**kwargs)

    env.sdk.side_effect = parallel
    job = env.client.post(BATCH, json={"submission_ids": keys}).json()["data"]["job_id"]
    state = env.client.get(API + "/jobs/" + job).json()["data"]
    assert state["status"] == "completed" and state["done"] == len(keys)
    assert state["failed"] == 0 and not state["errors"]
    with env.db() as session:
        assert sorted(session.scalars(select(AIGradeResult.submission_id))) == keys


@pytest.mark.parametrize(
    "change",
    [
        {"final_grade": 8},
        {"final_feedback": "new"},
        {"criteria_scores": [{"criterion_id": "c1", "score": 8}]},
        {"approve": False},
    ],
)
def test_approved_note_only(env, change):
    assert env.client.post(GRADE, json={}).status_code == 200
    assert env.client.patch(EDIT, json={"approve": True}).status_code == 200
    for payload in (
        {"override_note": "note"},
        {"override_note": "updated", "approve": None},
    ):
        result = env.client.patch(EDIT, json=payload).json()["data"]
        assert result["grade_status"] == "approved"
        assert result["override_note"] == payload["override_note"]
    assert (
        env.client.patch(EDIT, json=change).json()["data"]["grade_status"] == "ai_draft"
    )


def test_batch_subset_and_regrade(env):
    for _ in range(2):
        response = env.client.post(
            BATCH, json={"submission_ids": [1, 4], "only_ungraded": False}
        )
        key = response.json()["data"]["job_id"]
        job = env.client.get(API + "/jobs/" + key).json()["data"]
        assert job["total"] == job["done"] == 1 and job["failed"] == 0
    with env.db() as session:
        assert len(session.scalars(select(AIGradeResult)).all()) == 2
        assert session.get(Submission, 4).grade_status == "approved"


def test_no_rubric(env):
    with env.db.begin() as session:
        session.get(Assignment, 1).active_rubric_id = None
    assert env.client.post(GRADE, json={}).status_code == 422
    assert env.client.post(BATCH, json={}).status_code == 422
    env.sdk.assert_not_called()
