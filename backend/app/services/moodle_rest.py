"""Async Moodle transport. Grade approval and dry-run belong to the sync service."""

import httpx

DEFAULT_URL = "https://lms.utb.edu.vn"


class MoodleError(Exception):
    def __init__(self, code="LMS_REQUEST_FAILED"):
        self.code = code
        self.status_code = {"LMS_AUTH_FAILED": 401, "LMS_NOT_CONNECTED": 400}.get(
            code, 502
        )
        super().__init__(code)


class MoodleClient:
    def __init__(self, base_url=DEFAULT_URL, *, transport=None):
        self.base = httpx.URL(base_url.rstrip("/") + "/")
        if (
            self.base.scheme != "https"
            or not self.base.host
            or self.base.userinfo
            or self.base.query
            or self.base.fragment
        ):
            raise ValueError("Expected Moodle HTTPS base URL")
        self.http = httpx.AsyncClient(transport=transport, timeout=30, trust_env=False)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.aclose()

    async def aclose(self):
        await self.http.aclose()

    def local_url(self, path):
        url = self.base.join(path)
        if url.copy_with(path="/", query=None, fragment=None) != self.base.copy_with(
            path="/"
        ):
            raise MoodleError()
        return url

    async def request(self, method, path, **kwargs):
        try:
            response = await self.http.request(method, self.local_url(path), **kwargs)
        except httpx.HTTPError:
            raise MoodleError() from None
        if response.status_code in (401, 403):
            raise MoodleError("LMS_AUTH_FAILED")
        if response.is_error:
            raise MoodleError()
        return response


def _ids(name, values):
    if isinstance(values, int):
        values = [values]
    return {f"{name}[{i}]": v for i, v in enumerate(values)}


def _grade(userid, grade, feedback=None, attemptnumber=-1, workflowstate=""):
    fields = {
        "userid": userid,
        "grade": grade,
        "attemptnumber": attemptnumber,
        "workflowstate": workflowstate,
        "addattempt": 0,
    }
    if feedback is not None:
        fields["plugindata[assignfeedbackcomments_editor][text]"] = feedback
        fields["plugindata[assignfeedbackcomments_editor][format]"] = 2
    return fields


class MoodleRestClient(MoodleClient):
    def __init__(self, base_url=DEFAULT_URL, token=None, *, transport=None):
        super().__init__(base_url, transport=transport)
        self._token = token

    async def _call(self, function, **params):
        if not self._token:
            raise MoodleError("LMS_NOT_CONNECTED")
        response = await self.request(
            "POST",
            "webservice/rest/server.php",
            data=dict(
                wstoken=self._token,
                wsfunction=function,
                moodlewsrestformat="json",
                **params,
            ),
        )
        if response.is_redirect:
            raise MoodleError("LMS_AUTH_FAILED")
        try:
            result = response.json()
        except ValueError:
            raise MoodleError() from None
        if isinstance(result, dict):
            if result.get("errorcode") in {
                "invalidtoken",
                "invalidlogin",
                "requireloginerror",
                "invalidsession",
                "sessionerror",
                "accessexception",
            }:
                raise MoodleError("LMS_AUTH_FAILED")
            if (
                result.get("exception")
                or result.get("errorcode")
                or result.get("warnings")
            ):
                raise MoodleError()
        if function.startswith("mod_assign_save_"):
            if result is not None and result != {} and result != []:
                raise MoodleError()
        elif function.startswith("core_enrol_"):
            if not isinstance(result, list):
                raise MoodleError()
        else:
            key = {
                "core_webservice_get_site_info": "userid",
                "mod_assign_get_assignments": "courses",
                "mod_assign_get_submissions": "assignments",
            }[function]
            if not isinstance(result, dict) or key not in result:
                raise MoodleError()
        return result

    async def get_site_info(self):
        return await self._call("core_webservice_get_site_info")

    async def get_courses(self, user_id=None):
        if user_id is None:
            user_id = (await self.get_site_info())["userid"]
        return await self._call("core_enrol_get_users_courses", userid=user_id)

    async def get_enrolled_users(self, course_id):
        return await self._call("core_enrol_get_enrolled_users", courseid=course_id)

    async def get_assignments(self, course_ids):
        return await self._call(
            "mod_assign_get_assignments", **_ids("courseids", course_ids)
        )

    async def get_submissions(self, assignment_ids):
        return await self._call(
            "mod_assign_get_submissions", **_ids("assignmentids", assignment_ids)
        )

    async def download_file(self, url):
        target = self.local_url(url)
        prefix = self.base.path
        if target.path.startswith(prefix + "pluginfile.php/"):
            target = target.copy_with(
                path=prefix + "webservice/" + target.path[len(prefix) :]
            )
        if not target.path.startswith(prefix + "webservice/pluginfile.php/"):
            raise MoodleError()
        if not self._token:
            raise MoodleError("LMS_NOT_CONNECTED")
        response = await self.request(
            "GET", target.copy_set_param("token", self._token)
        )
        if response.is_redirect:
            raise MoodleError("LMS_AUTH_FAILED")
        if (
            "application/json" in response.headers.get("content-type", "")
            and "content-disposition" not in response.headers
        ):
            try:
                payload = response.json()
            except ValueError:
                raise MoodleError() from None
            if isinstance(payload, dict) and "exception" in payload:
                if payload.get("errorcode") == "invalidtoken":
                    raise MoodleError("LMS_AUTH_FAILED")
                raise MoodleError()
        return response.content

    async def save_grade(
        self,
        assignment_id,
        userid,
        grade,
        feedback=None,
        *,
        attemptnumber=-1,
        workflowstate="",
    ):
        return await self._call(
            "mod_assign_save_grade",
            assignmentid=assignment_id,
            applytoall=0,
            **_grade(userid, grade, feedback, attemptnumber, workflowstate),
        )

    async def save_grades(self, assignment_id, grades):
        params = {}
        for i, row in enumerate(grades):
            for field, value in _grade(**row).items():
                name, _, suffix = field.partition("[")
                key = f"grades[{i}][{name}]"
                params[key + ("[" + suffix if suffix else "")] = value
        if not params:
            raise ValueError("Empty grades")
        return await self._call(
            "mod_assign_save_grades", assignmentid=assignment_id, applytoall=0, **params
        )
