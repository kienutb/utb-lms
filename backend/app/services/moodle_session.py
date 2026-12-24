"""Moodle web forms and read-only grading table fallback."""

import re
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from .moodle_rest import DEFAULT_URL, MoodleClient, MoodleError


def parse_sesskey(html):
    soup = BeautifulSoup(html, "html.parser")
    field = soup.select_one('[name="sesskey"][value]')
    if field:
        return field["value"]
    match = re.search(r"""(?:["']?sesskey["']?\s*[:=]\s*["']?)([\w-]+)""", html)
    return match[1] if match else None


def _query(url, key):
    return parse_qs(urlsplit(url).query).get(key, [None])[0]


def _fields(form):
    fields = {}
    for control in form.select("input[name], textarea[name], select[name]"):
        kind = control.get("type", "").lower()
        if control.has_attr("disabled") or kind in {
            "submit",
            "button",
            "file",
            "reset",
            "image",
        }:
            continue
        if kind in {"checkbox", "radio"} and not control.has_attr("checked"):
            continue
        value = control.get("value", "")
        if control.name == "textarea":
            value = control.get_text()
        if control.name == "select":
            options = control.select("option[selected]")
            if not options and not control.has_attr("multiple"):
                options = control.select("option")[:1]
            if not options:
                continue
            values = [o.get("value", o.get_text()) for o in options]
            value = values if control.has_attr("multiple") else values[0]
        fields[control["name"]] = value
    return fields


class MoodleSessionClient(MoodleClient):
    def __init__(self, base_url=DEFAULT_URL, cookie=None, *, transport=None):
        super().__init__(base_url, transport=transport)
        self.sesskey = None
        if cookie:
            self.http.cookies.set(
                "MoodleSession",
                cookie.removeprefix("MoodleSession="),
                domain=self.base.host,
            )

    @property
    def cookie(self):
        return self.http.cookies.get("MoodleSession")

    async def _page(self, path, *, data=None, params=None, login=False):
        response = await self.request(
            "POST" if data is not None else "GET", path, data=data, params=params
        )
        for _ in range(6):
            if not response.is_redirect:
                break
            if response.status_code not in (301, 302, 303) or not response.headers.get(
                "location"
            ):
                raise MoodleError()
            target = response.url.join(response.headers["location"])
            if target.path.endswith("/login/index.php") and not login:
                raise MoodleError("LMS_AUTH_FAILED")
            response = await self.request("GET", target)
        else:
            raise MoodleError()
        soup = BeautifulSoup(response.text, "html.parser")
        if not login:
            if soup.select_one(
                'input[name="password"],body.notloggedin,#page-login-index'
            ) or response.url.path.endswith("/login/index.php"):
                self.sesskey = None
                raise MoodleError("LMS_AUTH_FAILED")
            if soup.select_one(".errorbox, #page-error"):
                raise MoodleError()
            self.sesskey = parse_sesskey(response.text) or self.sesskey
        return soup, response.url

    async def login(self, username=None, password=None):
        self.sesskey = None
        if username is not None:
            page, _ = await self._page("login/index.php", login=True)
            token = page.select_one('input[name="logintoken"]')
            data = {"username": username, "password": password}
            if token:
                data["logintoken"] = token["value"]
            await self._page("login/index.php", data=data)
        page, _ = await self._page("my/")
        if not self.sesskey:
            raise MoodleError("LMS_AUTH_FAILED")
        name = page.select_one(".usertext,.userbutton .username")
        return {"fullname": name.get_text(strip=True) if name else None}

    async def get_courses(self):
        page, _ = await self._page("my/courses.php")
        courses = {}
        for link in page.select('a[href*="course/view.php"]'):
            cid = _query(link["href"], "id")
            if cid and cid.isdigit():
                courses[int(cid)] = {
                    "id": int(cid),
                    "fullname": link.get_text(" ", strip=True),
                }
        return list(courses.values())

    async def get_sections(self, course_id):
        page, _ = await self._page("course/view.php", params={"id": course_id})
        sections = []
        for node in page.select('[id^="section-"], [data-sectionnum]'):
            number = node.get(
                "data-sectionnum", node.get("id", "").removeprefix("section-")
            )
            if number.isdigit():
                title = node.select_one(".sectionname,h3,h2")
                sections.append(
                    {
                        "section": int(number),
                        "name": title.get_text(strip=True) if title else "",
                    }
                )
        return sections

    async def create_assignment(
        self, course_id, section, title, description_html="", **fields
    ):
        return await self._modedit(
            {"add": "assign", "course": course_id, "section": section},
            title,
            description_html,
            fields,
        )

    async def update_assignment(
        self, cmid, title=None, description_html=None, **fields
    ):
        return await self._modedit({"update": cmid}, title, description_html, fields)

    async def _modedit(self, params, title, description, changes):
        path = "course/modedit.php"
        page, _ = await self._page(path, params=params)
        form = page.select_one('form.mform,form[action*="modedit.php"]')
        if not form or not self.sesskey:
            raise MoodleError()
        data = _fields(form)
        if data.get("modulename", "assign") != "assign":
            raise MoodleError()
        if title is not None:
            data["name"] = title
        if description is not None:
            data["introeditor[text]"] = description
            data["introeditor[format]"] = 1
        protected = {
            "sesskey",
            "course",
            "update",
            "add",
            "instance",
            "coursemodule",
            "modulename",
            "module",
            "cancel",
        }
        if protected.intersection(changes):
            raise ValueError("Reserved Moodle fields")
        data.update(changes, sesskey=self.sesskey, submitbutton="1")
        result, url = await self._page(path, data=data)
        if not url.path.endswith("/mod/assign/view.php") or result.select_one(
            ".invalid-feedback:not(:empty),.alert-danger"
        ):
            raise MoodleError()
        cmid = _query(str(url), "id")
        if not cmid or not cmid.isdigit():
            raise MoodleError()
        return {"cmid": int(cmid)}

    async def get_submissions(self, cmid):
        page, url = await self._page(
            "mod/assign/view.php", params={"id": cmid, "action": "grading"}
        )
        rows = []
        seen = set()
        while True:
            table = page.select_one(
                ".gradingtable table,table.generaltable,table.gradingtable"
            )
            if not table or url in seen:
                raise MoodleError()
            seen.add(url)
            for row in table.select("tr"):
                user = row.select_one(
                    'a[href*="user/view.php"],a[href*="user/profile.php"]'
                )
                check = row.select_one('input[name="selectedusers[]"]')
                uid = (
                    row.get("data-userid")
                    or (check.get("value") if check else None)
                    or (_query(user["href"], "id") if user else None)
                )
                if not uid or not uid.isdigit():
                    continue
                state = row.select_one('[class*="submissionstatus"],.status')
                status = (
                    next(
                        (
                            c.removeprefix("submissionstatus")
                            for c in state.get("class", [])
                            if c.startswith("submissionstatus")
                            and c != "submissionstatus"
                        ),
                        None,
                    )
                    if state
                    else None
                )
                files = [
                    str(self.local_url(url.join(a["href"])))
                    for a in row.select('a[href*="pluginfile.php"]')
                ]
                rows.append(
                    {
                        "userid": int(uid),
                        "status": status
                        or (state.get_text(strip=True) if state else None),
                        "files": files,
                    }
                )
            link = page.select_one(
                '.pagination a[rel="next"],.pagination a.next, .paging a.next'
            )
            if not link:
                return rows
            page, url = await self._page(url.join(link["href"]))
