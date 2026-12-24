from urllib.parse import parse_qs

import httpx
import pytest

from app.services.moodle_hybrid import HybridMoodleConnector
from app.services.moodle_rest import MoodleError, MoodleRestClient
from app.services.moodle_session import MoodleSessionClient, parse_sesskey

pytestmark = pytest.mark.anyio


async def test_rejected_form():
    def handle(req):
        return httpx.Response(
            200, text='<form class="mform"><input name="sesskey" value="csrf"></form>'
        )

    async with MoodleSessionClient(
        BASE, "mock", transport=httpx.MockTransport(handle)
    ) as client:
        with pytest.raises(MoodleError, match="LMS_REQUEST_FAILED"):
            await client.update_assignment(42, "Edit")


async def test_external_redirect():
    def handle(req):
        assert req.url.host == "moodle.invalid"
        return httpx.Response(302, headers={"location": "https://other.invalid/"})

    async with MoodleSessionClient(
        BASE, "mock", transport=httpx.MockTransport(handle)
    ) as client:
        with pytest.raises(MoodleError, match="LMS_REQUEST_FAILED"):
            await client.login()


BASE = "https://moodle.invalid"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def fields(req):
    return {
        k: v[0]
        for k, v in parse_qs(req.content.decode(), keep_blank_values=True).items()
    }


async def test_rest():
    calls = {}

    def handle(req):
        if req.method == "GET":
            assert req.url.path == "/webservice/pluginfile.php/42/a.txt"
            assert req.url.params["token"] == "dummy"
            return httpx.Response(200, content=b"file")
        assert req.url.path == "/webservice/rest/server.php"
        data = fields(req)
        assert data["wstoken"] == "dummy" and data["moodlewsrestformat"] == "json"
        fn = data["wsfunction"]
        calls[fn] = data
        if fn.startswith("mod_assign_save"):
            return httpx.Response(200, text="null")
        return httpx.Response(
            200,
            json={
                "core_webservice_get_site_info": {"userid": 9},
                "core_enrol_get_users_courses": [],
                "core_enrol_get_enrolled_users": [],
                "mod_assign_get_assignments": {"courses": []},
                "mod_assign_get_submissions": {"assignments": []},
            }[fn],
        )

    async with HybridMoodleConnector(
        MoodleRestClient(BASE, "dummy", transport=httpx.MockTransport(handle))
    ) as client:
        assert (await client.connect())["rest_enabled"]
        await client.get_courses()
        await client.get_enrolled_users(11)
        await client.get_assignments([11, 12])
        await client.get_submissions(55)
        await client.save_grade(55, 2, 8.5, "Tốt")
        await client.save_grades(
            55, [{"userid": 2, "grade": 9, "feedback": "ok"}, {"userid": 3, "grade": 0}]
        )
        assert await client.download_file(BASE + "/pluginfile.php/42/a.txt") == b"file"
        with pytest.raises(MoodleError):
            await client.download_file("https://other.invalid/pluginfile.php/42/a.txt")
    assert calls["core_enrol_get_users_courses"]["userid"] == "9"
    assert calls["core_enrol_get_enrolled_users"]["courseid"] == "11"
    assert calls["mod_assign_get_assignments"]["courseids[1]"] == "12"
    assert calls["mod_assign_get_submissions"]["assignmentids[0]"] == "55"
    assert (
        calls["mod_assign_save_grade"][
            "plugindata[assignfeedbackcomments_editor][text]"
        ]
        == "Tốt"
    )
    batch = calls["mod_assign_save_grades"]
    assert batch["grades[0][plugindata][assignfeedbackcomments_editor][text]"] == "ok"
    assert batch["grades[1][grade]"] == "0" and batch["applytoall"] == "0"


async def test_web_login_and_forms():
    def handle(req):
        path = req.url.path
        if path == "/login/index.php":
            if req.method == "GET":
                return httpx.Response(
                    200, text='<input name="logintoken" value="nonce">'
                )
            assert fields(req) == {
                "username": "teacher",
                "password": "fake",
                "logintoken": "nonce",
            }
            return httpx.Response(
                303,
                headers={
                    "Location": "/my/",
                    "Set-Cookie": "MoodleSession=mock; Path=/",
                },
            )
        assert "MoodleSession=mock" in req.headers["cookie"]
        if path == "/my/":
            return httpx.Response(
                200, text='<script>M.cfg={"sesskey":"csrf"};</script>'
            )
        if path == "/my/courses.php":
            return httpx.Response(
                200, text='<a href="/course/view.php?id=11">Course</a>'
            )
        if path == "/course/view.php":
            return httpx.Response(200, text='<li id="section-2"><h3>Week</h3></li>')
        if path == "/mod/assign/view.php":
            return httpx.Response(200, text="saved")
        assert path == "/course/modedit.php"
        if req.method == "GET":
            assert dict(req.url.params) in [
                {"add": "assign", "course": "11", "section": "2"},
                {"update": "42"},
            ]
            return httpx.Response(
                200,
                text='<form class="mform"><input name="sesskey" value="fresh"><input type="hidden" name="instance" value="55"><textarea name="introeditor[text]">old</textarea></form>',
            )
        data = fields(req)
        assert data["sesskey"] == "fresh" and data["instance"] == "55"
        assert (
            data["introeditor[text]"] == {"New": "hello", "Edit": "old"}[data["name"]]
        )
        return httpx.Response(303, headers={"Location": "/mod/assign/view.php?id=42"})

    async with HybridMoodleConnector(
        session=MoodleSessionClient(BASE, transport=httpx.MockTransport(handle))
    ) as client:
        assert (await client.connect("teacher", "fake"))["session_enabled"]
        assert client.session.sesskey == "csrf"
        assert (await client.get_courses())[0]["id"] == 11
        assert (await client.get_sections(11))[0]["section"] == 2
        assert await client.create_assignment(11, 2, "New", "hello") == {"cmid": 42}
        assert await client.update_assignment(42, "Edit") == {"cmid": 42}
        with pytest.raises(MoodleError, match="LMS_NOT_CONNECTED"):
            await client.save_grade(55, 2, 7)


@pytest.mark.parametrize("enabled", [True, False])
async def test_fallback(enabled):
    def handle(req):
        if req.method == "POST":
            if enabled and fields(req)["wsfunction"] == "core_webservice_get_site_info":
                return httpx.Response(200, json={"userid": 9})
            return httpx.Response(200, json={"errorcode": "webservicedisabled"})
        assert req.headers["cookie"] == "MoodleSession=mock"
        if req.url.path == "/my/":
            return httpx.Response(
                200, text='<a href="/login/logout.php?sesskey=csrf">Logout</a>'
            )
        assert req.url.params["id"] == "42"
        return httpx.Response(
            200,
            text='<table class="generaltable"><tr data-userid="2"><td class="submissionstatussubmitted">OK</td><td><a href="/pluginfile.php/1/x">x</a></td></tr></table>',
        )

    transport = httpx.MockTransport(handle)
    async with HybridMoodleConnector(
        MoodleRestClient(BASE, "dummy", transport=transport),
        MoodleSessionClient(BASE, "mock", transport=transport),
    ) as client:
        assert (await client.connect())["rest_enabled"] is enabled
        result = await client.get_submissions(55, cmid=42)
        assert result["assignments"][0]["submissions"] == [
            {
                "userid": 2,
                "status": "submitted",
                "files": [BASE + "/pluginfile.php/1/x"],
            }
        ]


async def test_auth_errors():
    assert parse_sesskey('<input name="sesskey" value="test">') == "test"
    async with MoodleRestClient(
        BASE,
        "dummy",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"errorcode": "invalidtoken"})
        ),
    ) as client:
        with pytest.raises(MoodleError, match="LMS_AUTH_FAILED"):
            await client.get_site_info()
    async with MoodleSessionClient(
        BASE,
        "mock",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, text='<input name="password">')
        ),
    ) as client:
        with pytest.raises(MoodleError, match="LMS_AUTH_FAILED"):
            await client.login()
