"""REST-first reads. Never retry writes through another transport."""

from .moodle_rest import MoodleError, MoodleRestClient
from .moodle_session import MoodleSessionClient


class HybridMoodleConnector:
    def __init__(
        self,
        rest: MoodleRestClient | None = None,
        session: MoodleSessionClient | None = None,
    ):
        self.rest = rest
        self.session = session
        self.rest_enabled = rest is not None
        self.session_enabled = session is not None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.aclose()

    async def aclose(self):
        for client in (self.rest, self.session):
            if client:
                await client.aclose()

    async def connect(self, username=None, password=None):
        self.rest_enabled = self.session_enabled = False
        info = {}
        errors = []
        if self.rest:
            try:
                info = await self.rest.get_site_info()
                self.rest_enabled = True
            except MoodleError as error:
                errors.append(error)
        if self.session:
            try:
                web = await self.session.login(username, password)
                self.session_enabled = True
                info = info or web
            except MoodleError as error:
                errors.append(error)
        if not (self.rest_enabled or self.session_enabled):
            for error in errors:
                if error.code == "LMS_AUTH_FAILED":
                    raise error
            raise errors[-1] if errors else MoodleError("LMS_NOT_CONNECTED")
        return {
            "connected": True,
            "username": info.get("username"),
            "rest_enabled": self.rest_enabled,
            "session_enabled": self.session_enabled,
            "display_name": info.get("fullname"),
            "moodle_user_id": info.get("userid"),
        }

    def _rest(self):
        if not self.rest_enabled:
            raise MoodleError("LMS_NOT_CONNECTED")
        return self.rest

    def _web(self):
        if not self.session_enabled:
            raise MoodleError("LMS_NOT_CONNECTED")
        return self.session

    async def get_site_info(self):
        return await self._rest().get_site_info()

    async def get_courses(self, user_id=None):
        if self.rest_enabled:
            try:
                return await self.rest.get_courses(user_id)
            except MoodleError:
                if not self.session_enabled:
                    raise
        return await self._web().get_courses()

    async def get_enrolled_users(self, course_id):
        return await self._rest().get_enrolled_users(course_id)

    async def get_assignments(self, course_ids):
        return await self._rest().get_assignments(course_ids)

    async def get_submissions(self, assignment_id, *, cmid=None):
        if self.rest_enabled:
            try:
                return await self.rest.get_submissions(assignment_id)
            except MoodleError:
                if not self.session_enabled or cmid is None:
                    raise
        if cmid is None:
            raise ValueError("Web fallback requires cmid")
        rows = await self._web().get_submissions(cmid)
        return {
            "assignments": [{"assignmentid": assignment_id, "submissions": rows}],
            "warnings": [],
        }

    async def download_file(self, url):
        if self.rest_enabled:
            try:
                return await self._rest().download_file(url)
            except MoodleError:
                if not self.session_enabled:
                    raise
        return await self._web().download_file(url)

    async def save_grade(self, *args, **kwargs):
        return await self._rest().save_grade(*args, **kwargs)

    async def save_grades(self, assignment_id, grades):
        return await self._rest().save_grades(assignment_id, grades)

    async def get_sections(self, course_id):
        return await self._web().get_sections(course_id)

    async def create_assignment(self, *args, **kwargs):
        return await self._web().create_assignment(*args, **kwargs)

    async def update_assignment(self, *args, **kwargs):
        return await self._web().update_assignment(*args, **kwargs)
