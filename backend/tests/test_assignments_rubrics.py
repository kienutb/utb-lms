import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, Mock
from urllib.parse import parse_qs

import httpx
import pytest
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from google.genai.errors import APIError
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import db, security
from app.config import settings
from app.main import app
from app.models import Assignment, Course, LMSConnection, Rubric, Student, Submission
from app.routers import health, rubrics
from app.schemas import AISettings
from app.services import ai_grader, course_sync
from app.services.ai_providers import gemini, openai_client
from app.services.moodle_rest import MoodleError, MoodleRestClient
from app.services.moodle_session import MoodleSessionClient

LIST = "/api/v1/courses/1/assignments"
CLONE = "/api/v1/assignments/1/clone"
RUBRIC = "/api/v1/assignments/1/rubric"
GENERATE = "/api/v1/rubrics/generate-ai"
TASK = {
    "title": "Mock",
    "max_grade": 10,
    "description": "Bài mẫu",
    "sample_answer": "abc",
}
CRITERION = {
    "criterion_id": "c1",
    "title": "Ý 1",
    "description": "Tính tổng",
    "max_score": 10,
    "sample_answer": None,
}
BODY = {"name": "Rubric thử", "criteria": [CRITERION]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = db.make_engine(tmp_path)
    db.Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(db, "SessionLocal", factory)
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "lms_base_url", "https://mock.invalid")
    monkeypatch.setattr(security, "decrypt", lambda value: value)
    monkeypatch.setattr(security, "encrypt", lambda value: value)
    with factory.begin() as session:
        session.add_all(
            Course(
                id=i,
                moodle_course_id=i + 10,
                source="lms",
                fullname="Mock",
                shortname=str(i),
            )
            for i in range(1, 4)
        )
        session.add(
            LMSConnection(
                auth_mode="cookie",
                base_url=settings.lms_base_url,
                session_enabled=1,
                encrypted_session_cookie="MoodleSession=fake-cookie",
                rest_enabled=1,
                encrypted_ws_token="fake-token",
            )
        )
        session.flush()
        session.add(
            Assignment(id=1, course_id=1, title="Source", source="lms", max_grade=10)
        )

    class TransportSession(MoodleSessionClient):
        create_assignment = MoodleSessionClient.create_assignment
        _page = MoodleSessionClient._page

    create = AsyncMock(return_value={"cmid": 41})
    read = AsyncMock(
        return_value={"courses": [{"id": 11, "assignments": [{"id": 88, "cmid": 41}]}]}
    )
    monkeypatch.setattr(MoodleSessionClient, "create_assignment", create)
    monkeypatch.setattr(
        MoodleSessionClient, "_page", AsyncMock(side_effect=MoodleError())
    )
    monkeypatch.setattr(MoodleRestClient, "get_assignments", read)
    g, o = MagicMock(), MagicMock()
    monkeypatch.setattr(gemini.genai, "Client", g)
    monkeypatch.setattr(openai_client, "OpenAI", o)
    monkeypatch.setattr(
        rubrics,
        "load_ai_settings",
        lambda: AISettings(gemini_api_key="fake-g", openai_api_key="fake-o"),
    )
    try:
        yield NS(
            session_type=TransportSession,
            client=TestClient(app),
            db=factory,
            create=create,
            read=read,
            g=g,
            o=o,
            google=g.return_value.__enter__.return_value.models.generate_content,
            chat=o.return_value.__enter__.return_value.chat.completions.parse,
        )
    finally:
        engine.dispose()


def test_statistics(env):
    with env.db.begin() as session:
        for i in range(1, 5):
            session.add(
                Student(
                    id=i,
                    course_id=1,
                    mssv=f"mock{i}",
                    full_name="Mock",
                    normalized_name="mock",
                )
            )
        session.flush()
        for i, attempt, status, grade in [
            (1, 0, "submitted", "ai_draft"),
            (1, 1, "late", "approved"),
            (2, 0, "submitted", "synced"),
            (3, 0, "missing", "ungraded"),
            (4, 0, "submitted", "ai_draft"),
        ]:
            session.add(
                Submission(
                    assignment_id=1,
                    student_id=i,
                    attempt_number=attempt,
                    status=status,
                    grade_status=grade,
                    submission_type="file",
                )
            )
    result = env.client.get(LIST).json()["data"]
    assert result[0]["submission_stats"] == {
        "total_students": 4,
        "submitted": 3,
        "ai_draft": 1,
        "approved": 1,
        "synced": 1,
    }
    assert env.client.get("/api/v1/courses/99/assignments").status_code == 404


def test_create(env):
    response = env.client.post(
        LIST,
        json={
            "title": "Mock",
            "section_number": 2,
            "allow_onlinetext": True,
            "max_grade": 20,
            "due_at": "2026-04-01T17:30:00Z",
        },
    )
    result = response.json()["data"]
    assert result["moodle_cmid"] == 41 and result["moodle_assign_id"] == 88
    assert env.create.await_args.args[:3] == (11, 2, "Mock")
    fields = env.create.await_args.kwargs
    assert (
        fields["grade[modgrade_point]"] == 20
        and fields["assignsubmission_onlinetext_enabled"] == 1
    )
    assert fields["duedate[day]"] == 2 and fields["duedate[hour]"] == 0
    assert "fake-" not in response.text
    assert len(env.client.get(LIST).json()["data"]) == 2


def test_optional_lookup_failure(env):
    env.read.side_effect = MoodleError()
    response = env.client.post(LIST, json={"title": "Mock"})
    assert response.json()["data"]["moodle_assign_id"] is None
    env.create.assert_awaited_once()


@pytest.mark.parametrize("course,expected", [("11", 88), ("12", None)])
def test_session_only_instance(env, monkeypatch, course, expected):
    with env.db.begin() as session:
        session.get(LMSConnection, 1).rest_enabled = 0
    fields = {
        "course": course,
        "coursemodule": "41",
        "modulename": "assign",
        "instance": "88",
    }
    html = (
        '<form class="mform">'
        + "".join(
            f'<input type="hidden" name="{key}" value="{value}">'
            for key, value in fields.items()
        )
        + "</form>"
    )
    page = AsyncMock(return_value=(BeautifulSoup(html, "html.parser"), None))
    monkeypatch.setattr(MoodleSessionClient, "_page", page)
    result = env.client.post(LIST, json={"title": "Mock"}).json()["data"]
    assert result["moodle_assign_id"] == expected
    page.assert_awaited_once_with("course/modedit.php", params={"update": 41})
    env.read.assert_not_awaited()


def test_saved_ai_config(env, monkeypatch):
    monkeypatch.setattr(rubrics, "load_ai_settings", health.load_ai_settings)
    (settings.data_dir / "ai.enc").write_text("mock-encrypted", encoding="ascii")
    monkeypatch.setattr(
        security,
        "decrypt",
        lambda value: json.dumps(
            {
                "gemini_api_key": "mock-stored-key",
                "quality": "accurate",
                "rounding_step": 0.5,
            }
        ),
    )
    env.google.return_value = NS(
        text=json.dumps({"criteria": [CRITERION]}), usage_metadata=None
    )
    response = env.client.post(GENERATE, json=TASK)
    assert response.json()["data"]["rounding_step"] == 0.5
    assert env.g.call_args.kwargs["api_key"] == "mock-stored-key"
    assert env.google.call_args.kwargs["model"] == settings.gemini_model_accurate
    assert "mock-stored-key" not in response.text


@pytest.mark.parametrize(
    "extra",
    [
        {"max_grade": 0},
        {"max_grade": 10.5},
        {"max_grade": True},
        {"max_grade": False},
        {"allow_file": False},
        {"sesskey": "fake"},
        {"open_at": "2026-02-01T00:00Z", "due_at": "2026-01-01T00:00Z"},
    ],
)
def test_invalid_create(env, extra):
    assert env.client.post(LIST, json={"title": "Mock", **extra}).status_code == 422
    env.create.assert_not_awaited()


def test_session_required(env):
    with env.db.begin() as session:
        session.get(LMSConnection, 1).session_enabled = 0
    response = env.client.post(LIST, json={"title": "Mock"})
    assert (
        response.status_code == 400
        and response.json()["error"]["code"] == "LMS_NOT_CONNECTED"
    )
    env.create.assert_not_awaited()


@pytest.mark.parametrize("targets", [[2, 2], [1], [], [2, 99]])
def test_clone_preflight(env, targets):
    response = env.client.post(CLONE, json={"target_course_ids": targets})
    assert response.status_code == (404 if 99 in targets else 422)
    env.create.assert_not_awaited()


def test_clone(env, monkeypatch):
    connected = Mock(wraps=course_sync.connected)
    monkeypatch.setattr(course_sync, "connected", connected)
    env.create.side_effect = [{"cmid": 42}, {"cmid": 43}]
    result = env.client.post(CLONE, json={"target_course_ids": [2, 3]}).json()["data"]
    assert [(r["course_id"], r["title"], r["moodle_cmid"]) for r in result] == [
        (2, "Source", 42),
        (3, "Source", 43),
    ]
    assert [c.args[0] for c in env.create.await_args_list] == [12, 13]
    connected.assert_called_once()
    for request in env.create.await_args_list:
        point = request.kwargs["grade[modgrade_point]"]
        assert isinstance(point, int) and point == 10


@pytest.mark.parametrize("grade", [10, 10.0])
def test_modedit_form(env, monkeypatch, grade):
    posts = []

    def respond(request):
        if request.url.path == "/mod/assign/view.php":
            return httpx.Response(200, text="<body>OK</body>")
        assert request.url.path == "/course/modedit.php"
        if request.method == "GET":
            assert request.url.params["add"] == "assign"
            return httpx.Response(
                200,
                text="""
                <form class="mform" action="/course/modedit.php">
                  <input type="hidden" name="sesskey" value="mock1234">
                  <input type="hidden" name="modulename" value="assign">
                  <input type="checkbox" name="duedate[enabled]" value="1" checked>
                  <input name="grade[modgrade_point]" value="100">
                </form>""",
            )
        posts.append(parse_qs(request.content.decode()))
        return httpx.Response(303, headers={"Location": "/mod/assign/view.php?id=41"})

    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(
        course_sync,
        "MoodleSessionClient",
        lambda cookie: env.session_type(cookie=cookie, transport=transport),
    )
    response = env.client.post(
        LIST, json={"title": "Mock", "max_grade": grade, "due_at": None}
    )
    assert response.status_code == 200
    assert len(posts) == 1
    assert posts[0]["grade[modgrade_point]"] == ["10"]
    assert posts[0]["duedate[enabled]"] == ["0"]


@pytest.mark.parametrize("case", ["offline", "scale"])
def test_invalid_clone(env, case):
    with env.db.begin() as session:
        if case == "offline":
            session.get(Course, 3).source = "offline"
        else:
            session.get(Assignment, 1).max_grade = 0
    response = env.client.post(CLONE, json={"target_course_ids": [2, 3]})
    assert response.status_code == 422
    env.create.assert_not_awaited()


@pytest.mark.parametrize("field", ["title", "description"])
def test_blank_criterion(env, field):
    criteria = [{**CRITERION, field: " \t "}]
    assert (
        env.client.put(RUBRIC, json={**BODY, "criteria": criteria}).status_code == 422
    )
    env.google.return_value = NS(
        text=json.dumps({"criteria": criteria}), usage_metadata=None
    )
    response = env.client.post(GENERATE, json=TASK)
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "AI_PROVIDER_ERROR"
    env.chat.assert_not_called()


def test_trim_names(env):
    response = env.client.put(RUBRIC, json={**BODY, "name": "  Mock  "})
    assert response.json()["data"]["name"] == "Mock"
    assert rubrics.GenerateInput(**{**TASK, "title": "  Mock  "}).title == "Mock"


def test_concurrent_grade_change(env, monkeypatch):
    original = rubrics.validate_scores

    def change_grade(criteria, maximum):
        original(criteria, maximum)
        with env.db.begin() as other:
            other.get(Assignment, 1).max_grade = 20

    monkeypatch.setattr(rubrics, "validate_scores", change_grade)
    response = env.client.put(RUBRIC, json=BODY)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"
    with env.db() as session:
        assert session.get(Assignment, 1).max_grade == 20
        assert session.scalar(select(Rubric)) is None


def test_gemini_failure_without_fallback_key(env, monkeypatch):
    monkeypatch.setattr(
        rubrics, "load_ai_settings", lambda: AISettings(gemini_api_key="fake-g")
    )
    monkeypatch.setattr(ai_grader, "time", NS(monotonic=lambda: 0, sleep=Mock()))
    env.google.side_effect = APIError(503, {})
    response = env.client.post(GENERATE, json={**TASK, "provider": "auto"})
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "AI_PROVIDER_ERROR"
    assert env.google.call_count == 3
    env.o.assert_not_called()


def test_partial_clone(env):
    env.create.side_effect = [{"cmid": 42}, MoodleError("LMS_AUTH_FAILED")]
    response = env.client.post(CLONE, json={"target_course_ids": [2, 3]})
    assert response.status_code == 401
    assert response.json()["error"]["details"] == {
        "created_course_ids": [2],
        "failed_course_id": 3,
    }
    assert "fake-" not in response.text
    with env.db() as session:
        assert list(
            session.scalars(select(Assignment.course_id).order_by(Assignment.id))
        ) == [1, 2]


def test_versioning(env):
    assert env.client.get(RUBRIC).status_code == 404
    for version in (1, 2):
        data = env.client.put(RUBRIC, json={**BODY, "name": str(version)}).json()[
            "data"
        ]
        assert data["version"] == version and data["criteria"] == [CRITERION]
        assert env.client.get(RUBRIC).json()["data"] == data
    with env.db() as session:
        assert len(session.scalars(select(Rubric)).all()) == 2
        assert session.get(Assignment, 1).active_rubric_id == data["id"]


@pytest.mark.parametrize(
    "maximum,criteria",
    [
        (0, [CRITERION]),
        (-1, [CRITERION]),
        (9, [CRITERION]),
        (10, [{**CRITERION, "criterion_id": " "}]),
        (20, [CRITERION, {**CRITERION, "criterion_id": " c1 "}]),
    ],
)
def test_invalid_rubric(env, maximum, criteria):
    with env.db.begin() as session:
        session.get(Assignment, 1).max_grade = maximum
    response = env.client.put(RUBRIC, json={**BODY, "criteria": criteria})
    assert (
        response.status_code == 422
        and response.json()["error"]["code"] == "VALIDATION_ERROR"
    )
    assert env.client.get(RUBRIC).status_code == 404


@pytest.mark.parametrize("provider", ["gemini", "openai", "auto"])
def test_ai_draft(env, provider):
    proposal = rubrics.Proposal(criteria=[CRITERION])
    if provider == "auto":
        env.google.side_effect = APIError(
            403, {"error": {"status": "RESOURCE_EXHAUSTED"}}
        )
    else:
        env.google.return_value = NS(
            text=proposal.model_dump_json(), usage_metadata=None
        )
    env.chat.return_value = NS(
        choices=[NS(message=NS(parsed=proposal, refusal=None))], usage=None
    )
    response = env.client.post(GENERATE, json={**TASK, "provider": provider})
    data = response.json()["data"]
    assert data["criteria"] == [CRITERION] and data["fallback_triggered"] == (
        provider == "auto"
    )
    assert "fake-" not in response.text
    if provider != "openai":
        assert env.g.call_args.kwargs["api_key"] == "fake-g"
        assert "abc" in env.google.call_args.kwargs["contents"][0]
    else:
        env.google.assert_not_called()
    if provider != "gemini":
        assert env.o.call_args.kwargs["api_key"] == "fake-o"
    with env.db() as session:
        assert session.scalar(select(Rubric)) is None


def test_ai_errors(env, monkeypatch):
    env.google.return_value = NS(
        text=json.dumps({"criteria": [{**CRITERION, "max_score": 1}]}),
        usage_metadata=None,
    )
    response = env.client.post(GENERATE, json=TASK)
    assert (
        response.status_code == 502
        and response.json()["error"]["code"] == "AI_PROVIDER_ERROR"
    )
    env.chat.assert_not_called()
    monkeypatch.setattr(rubrics, "load_ai_settings", AISettings)
    response = env.client.post(GENERATE, json=TASK)
    assert (
        response.status_code == 400
        and response.json()["error"]["code"] == "AI_KEY_MISSING"
    )
