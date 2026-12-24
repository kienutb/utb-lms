import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import db, security
from app.config import ROOT, settings
from app.main import app
from app.models import (
    Assignment,
    Course,
    LMSConnection,
    Student,
    Submission,
    SubmissionFile,
)
from app.services import course_sync
from app.services.moodle_rest import MoodleRestClient
from app.services.moodle_session import MoodleSessionClient

API = "/api/v1"
HOST = "https://moodle.invalid"
TOKEN = "dummy-token"
URL = (
    HOST
    + "/webservice/pluginfile.php/5/assignsubmission_file/submission_files/7/file.pdf?token=private"
)


@pytest.fixture
def mock(monkeypatch):
    user = {
        "id": 5,
        "username": "2023a0001",
        "firstname": "Văn A",
        "lastname": "Nguyễn",
        "roles": [{"shortname": "student"}],
    }
    assignment = {
        "id": 31,
        "cmid": 81,
        "name": "Mock assignment",
        "grade": 10,
        "duedate": 200,
    }
    file = {"fileurl": URL, "filename": "file.pdf", "mimetype": "application/pdf"}
    submission = {
        "id": 73,
        "userid": 5,
        "status": "submitted",
        "attemptnumber": 1,
        "timemodified": 100,
        "plugins": [
            {"type": "file", "fileareas": [{"files": [file]}]},
            {
                "type": "onlinetext",
                "editorfields": [{"name": "onlinetext", "text": "<p>Mock</p>"}],
            },
        ],
    }
    responses = {
        "core_webservice_get_site_info": {
            "userid": 99,
            "username": "teacher",
            "fullname": "Mock Teacher",
        },
        "core_enrol_get_users_courses": [
            {"id": 17, "shortname": "C1", "fullname": "Mock Course"}
        ],
        "core_enrol_get_enrolled_users": [
            user,
            {"id": 99, "roles": [{"shortname": "editingteacher"}]},
        ],
        "mod_assign_get_assignments": {
            "courses": [{"id": 17, "assignments": [assignment]}]
        },
        "mod_assign_get_submissions": {
            "assignments": [{"assignmentid": 31, "submissions": [submission]}]
        },
        "files": [],
        "submission": submission,
        "file": file,
        "user": user,
        "calls": [],
    }

    def handle(req):
        assert req.url.host == "moodle.invalid"
        responses["calls"].append(req.url.path)
        if req.url.path == "/webservice/rest/server.php":
            params = parse_qs(req.content.decode())
            if params["wstoken"] != [TOKEN]:
                return httpx.Response(
                    200, json={"errorcode": "invalidtoken", "message": "dummy-secret"}
                )
            fn = params["wsfunction"][0]
            assert not fn.startswith("mod_assign_save")
            if fn == "mod_assign_get_submissions":
                assert params["assignmentids[0]"] == ["31"]
            return httpx.Response(200, json=responses[fn])
        if req.url.path.startswith("/webservice/pluginfile.php/"):
            responses["files"].append(req.url.path)
            if req.url.path.endswith("failed.pdf"):
                return httpx.Response(503)
            assert req.url.params["token"] == TOKEN
            return httpx.Response(
                responses.get("file_status", 200),
                content=responses.get("content", b"mock pdf"),
            )
        if req.url.path == "/login/index.php":
            if req.method == "GET":
                return httpx.Response(
                    200, text='<input name="logintoken" value="nonce">'
                )
            assert parse_qs(req.content.decode())["password"] == ["dummy-pass"]
            return httpx.Response(
                303,
                headers={
                    "location": "/my/",
                    "set-cookie": "MoodleSessionutb=dummy-cookie; Path=/",
                },
            )
        assert req.headers["cookie"] == "MoodleSessionutb=dummy-cookie"
        if req.url.path == "/my/":
            return httpx.Response(200, text='{"sesskey":"dummykey"}')
        assert req.url.path == "/my/courses.php"
        return httpx.Response(
            200, text='<a href="/course/view.php?id=17">Mock Course</a>'
        )

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(
        course_sync,
        "MoodleRestClient",
        lambda **kw: MoodleRestClient(transport=transport, **kw),
    )
    monkeypatch.setattr(
        course_sync,
        "MoodleSessionClient",
        lambda **kw: MoodleSessionClient(transport=transport, **kw),
    )
    monkeypatch.setattr(settings, "lms_base_url", HOST)
    monkeypatch.setattr(settings, "app_secret_key", None)
    root = ROOT / "data"
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root) as tmp:
        directory = Path(tmp)
        monkeypatch.setattr(settings, "data_dir", directory)
        engine = db.make_engine(directory)
        monkeypatch.setattr(db, "engine", engine)
        monkeypatch.setattr(db, "SessionLocal", sessionmaker(engine))
        with TestClient(app, base_url="http://testserver" + API + "/") as client:
            yield client, responses


def setup_course(client):
    assert client.post("lms/connect", json={"rest_token": TOKEN}).status_code == 200
    result = client.get("lms/courses?refresh=true").json()["data"]
    assert result[0]["moodle_course_id"] == 17
    return result[0]["id"]


def test_status_and_failed_reconnect(mock):
    client, state = mock
    assert not client.get("lms/status").json()["data"]["connected"]
    assert (
        client.get("lms/courses?refresh=true").json()["error"]["code"]
        == "LMS_NOT_CONNECTED"
    )
    assert (
        client.post(
            "lms/connect", json={"base_url": "https://127.0.0.1", "rest_token": TOKEN}
        ).status_code
        == 422
    )
    assert not state["calls"]
    setup_course(client)
    response = client.post("lms/connect", json={"rest_token": "dummy-secret"})
    assert (
        response.status_code == 401
        and response.json()["error"]["code"] == "LMS_AUTH_FAILED"
    )
    assert "dummy-secret" not in response.text
    status = client.get("lms/status")
    assert status.json()["data"]["username"] == "teacher" and TOKEN not in status.text
    with db.SessionLocal() as session:
        row = session.scalar(select(LMSConnection))
        assert (
            row.encrypted_ws_token != TOKEN
            and security.decrypt(row.encrypted_ws_token) == TOKEN
        )


@pytest.mark.parametrize(
    "credentials",
    [
        {"username": "teacher", "password": "dummy-pass"},
        {"session_cookie": "MoodleSessionutb=dummy-cookie; Path=/"},
    ],
)
def test_cookie_and_form(mock, credentials):
    client, _ = mock
    response = client.post("lms/connect", json=credentials)
    assert response.json()["data"]["session_enabled"]
    assert "dummy" not in response.text
    assert (
        client.get("lms/courses?refresh=true").json()["data"][0]["shortname"]
        == "course_17"
    )
    assert client.post("lms/courses/1/sync", json={}).status_code == 400
    with db.SessionLocal() as session:
        row = session.scalar(select(LMSConnection))
        assert (
            security.decrypt(row.encrypted_session_cookie)
            == "MoodleSessionutb=dummy-cookie"
        )
        assert security.decrypt(row.sesskey) == "dummykey"


def test_sync_repeat_and_change(mock):
    client, state = mock
    cid = setup_course(client)
    url = f"lms/courses/{cid}/sync"
    result = client.post(url, json={"download_files": True})
    assert result.json()["data"] == {
        "students_synced": 1,
        "assignments_synced": 1,
        "submissions_synced": 1,
        "files_downloaded": 1,
    }
    assert (
        client.get(f"courses/{cid}/students").json()["data"][0]["mssv"] == "2023a0001"
    )
    with db.SessionLocal() as session:
        sub = session.scalar(select(Submission))
        assert sub.submission_type == "mixed" and sub.onlinetext_html == "<p>Mock</p>"
        assert sub.status == "submitted"
        sub.final_grade = 9
        sub.grade_status = "approved"
        session.commit()
    assert client.post(url, json={}).json()["data"]["files_downloaded"] == 0
    assert len(state["files"]) == 1
    with db.SessionLocal() as session:
        assert session.scalars(select(Submission)).one().grade_status == "approved"
        assert session.scalars(select(Assignment)).one().moodle_cmid == 81
        file = session.scalars(select(SubmissionFile)).one()
        assert "token" not in file.source_url
        assert (
            hashlib.sha256(Path(file.local_path).read_bytes()).hexdigest()
            == file.sha256
        )
    state["submission"].update(
        timemodified=300, plugins=[state["submission"]["plugins"][0]]
    )
    state["content"] = b"new pdf"
    assert client.post(url, json={}).status_code == 200
    with db.SessionLocal() as session:
        sub = session.scalars(select(Submission)).one()
        assert sub.grade_status == "ungraded" and sub.final_grade is None
        assert sub.status == "late" and sub.onlinetext_html is None
        assert (
            Path(session.scalars(select(SubmissionFile)).one().local_path).read_bytes()
            == b"new pdf"
        )
    courses = client.get("lms/courses?refresh=true").json()["data"]
    assert (
        len(courses) == 1
        and courses[0]["student_count"] == courses[0]["assignment_count"] == 1
    )


def test_metadata_only_and_dedup(mock):
    client, state = mock
    cid = setup_course(client)
    url = f"lms/courses/{cid}/sync"
    files = state["submission"]["plugins"][0]["fileareas"][0]["files"]
    files.append(
        {"filename": "other.pdf", "fileurl": URL.replace("file.pdf", "other.pdf")}
    )
    assert (
        client.post(url, json={"download_files": False}).json()["data"][
            "files_downloaded"
        ]
        == 0
    )
    assert not state["files"]
    assert client.post(url, json={}).json()["data"]["files_downloaded"] == 1
    with db.SessionLocal() as session:
        rows = session.scalars(select(SubmissionFile)).all()
        assert len(rows) == 2 and rows[0].local_path == rows[1].local_path


def test_failure_rolls_back(mock):
    client, state = mock
    cid = setup_course(client)
    state["submission"]["plugins"][0]["fileareas"][0]["files"].append(
        {"filename": "failed.pdf", "fileurl": URL.replace("file.pdf", "failed.pdf")}
    )
    result = client.post(f"lms/courses/{cid}/sync", json={})
    assert (
        result.status_code == 502
        and result.json()["error"]["code"] == "LMS_REQUEST_FAILED"
    )
    with db.SessionLocal() as session:
        assert len(state["files"]) == 2
        assert not list((settings.data_dir / "submissions" / "lms").iterdir())
        assert session.scalar(select(Student)) is None
        assert session.get(Course, cid).last_synced_at is None
    assert client.get("courses/999/students").status_code == 404
    assert client.post("lms/courses/999/sync", json={}).status_code == 404


def test_offline(mock):
    client, _ = mock
    folder = settings.data_dir / "mock-course"
    folder.mkdir()
    wb = Workbook()
    wb.properties.creator = wb.properties.lastModifiedBy = "Phan Trung Kiên"
    wb.active.append(["First name", "Last name", "Username", "Email address", "Groups"])
    wb.active.append(["Văn A", "Nguyễn", "2023a0001", "mock@example.invalid", "A"])
    wb.save(folder / "participants.xlsx")
    wb.close()
    submission = folder / "Mock" / "Nguyễn Văn A_301_assignsubmission_file"
    submission.mkdir(parents=True)
    (submission / "mock.txt").write_text("Mock", encoding="utf-8")
    result = client.post(
        "lms/import-offline", json={"local_dir": str(folder), "semester": "mock"}
    )
    data = result.json()["data"]
    assert len(data) == 8 and data["students_imported"] == 1
    assert (
        client.post(f"lms/courses/{data['course_id']}/sync", json={}).status_code == 409
    )
    assert (
        client.post(
            "lms/import-offline", json={"local_dir": str(folder / "absent")}
        ).status_code
        == 404
    )


def test_hybrid_partial_and_replacement(mock):
    client, _ = mock
    setup_course(client)
    response = client.post(
        "lms/connect",
        json={
            "auth_mode": "hybrid",
            "rest_token": "bad",
            "session_cookie": "MoodleSessionutb=dummy-cookie",
        },
    )
    data = response.json()["data"]
    assert data["connected"] and data["session_enabled"] and not data["rest_enabled"]
    assert "dummy-cookie" not in response.text
    with db.SessionLocal() as session:
        rows = session.scalars(select(LMSConnection).order_by(LMSConnection.id)).all()
        assert [row.is_active for row in rows] == [0, 1]
        assert all(row.encrypted_ws_token is None for row in rows)


def test_sync_warnings(mock):
    client, state = mock
    cid = setup_course(client)
    url = f"lms/courses/{cid}/sync"
    state["mod_assign_get_submissions"] = {
        "assignments": [],
        "warnings": [{"warningcode": "3"}],
    }
    assert client.post(url).json()["data"]["submissions_synced"] == 0
    state["mod_assign_get_submissions"]["warnings"][0]["warningcode"] = "1"
    assert client.post(url).status_code == 502


def test_latest_attempt_and_identity(mock):
    client, state = mock
    cid = setup_course(client)
    url = f"lms/courses/{cid}/sync"
    entries = state["mod_assign_get_submissions"]["assignments"][0]["submissions"]
    entries.append(
        {
            **entries[0],
            "id": 74,
            "attemptnumber": 2,
            "plugins": [entries[0]["plugins"][1]],
        }
    )
    assert client.post(url).json()["data"]["submissions_synced"] == 1
    state["user"]["id"] = 6
    assert client.post(url).status_code == 502
    with db.SessionLocal() as session:
        sub = session.scalars(select(Submission)).one()
        assert sub.attempt_number == 2 and sub.submission_type == "onlinetext"
        assert session.scalars(select(Student)).one().moodle_user_id == 5
