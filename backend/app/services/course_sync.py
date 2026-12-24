"""Read Moodle snapshots into local tables. The router owns the transaction."""

import hashlib
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

from sqlalchemy import select

from .. import security
from ..models import Assignment, Course, Student, Submission, SubmissionFile, utc_now
from .moodle_hybrid import HybridMoodleConnector
from .moodle_rest import MoodleError, MoodleRestClient
from .moodle_session import MoodleSessionClient
from .offline_importer import normalize_name


def connector(token=None, cookie=None, *, login=False):
    return HybridMoodleConnector(
        MoodleRestClient(token=token) if token else None,
        MoodleSessionClient(cookie=cookie) if cookie or login else None,
    )


def save_session(row, session):
    cookie = next(
        (
            item
            for item in session.http.cookies.jar
            if item.name.startswith("MoodleSession") and item.value
        ),
        None,
    )
    if not cookie:
        raise MoodleError("LMS_AUTH_FAILED")
    row.encrypted_session_cookie = security.encrypt(f"{cookie.name}={cookie.value}")
    row.sesskey = security.encrypt(session.sesskey) if session.sesskey else None


@asynccontextmanager
async def connected(row):
    if not row:
        raise MoodleError("LMS_NOT_CONNECTED")
    token = security.decrypt(row.encrypted_ws_token) if row.rest_enabled else None
    cookie = (
        security.decrypt(row.encrypted_session_cookie) if row.session_enabled else None
    )
    async with connector(token, cookie) as client:
        if client.session and row.sesskey:
            client.session.sesskey = security.decrypt(row.sesskey)
        yield client
        if client.session:
            save_session(row, client.session)


def positive(value):
    number = int(value)
    if number <= 0:
        raise MoodleError()
    return number


def timestamp(value):
    if not value:
        return None
    return datetime.fromtimestamp(int(value), UTC).isoformat().replace("+00:00", "Z")


def upsert_courses(db, courses):
    for item in courses:
        cid = positive(item["id"])
        course = db.scalar(select(Course).where(Course.moodle_course_id == cid))
        if not course:
            course = Course(moodle_course_id=cid, source="lms")
            db.add(course)
        course.shortname = item.get("shortname") or f"course_{cid}"
        course.fullname = item["fullname"] or course.shortname


def sync_students(db, course_id, users):
    current = list(db.scalars(select(Student).where(Student.course_id == course_id)))
    by_uid = {s.moodle_user_id: s for s in current if s.moodle_user_id}
    by_mssv = {s.mssv: s for s in current}
    roster = {}
    for user in users:
        roles = user.get("roles")
        if roles and not any(
            r.get("shortname") == "student" or r.get("roleid") == 5 for r in roles
        ):
            continue
        uid = positive(user["id"])
        mssv = (user.get("username") or user.get("idnumber") or "").strip()
        if not mssv:
            raise MoodleError()
        student = by_uid.get(uid) or by_mssv.get(mssv)
        if student is None:
            student = Student(course_id=course_id)
            db.add(student)
        if (
            student.moodle_user_id not in (None, uid)
            or uid in roster
            or by_mssv.get(mssv, student) is not student
        ):
            raise MoodleError()
        student.moodle_user_id = uid
        student.mssv = mssv
        student.first_name = user.get("firstname")
        student.last_name = user.get("lastname")
        student.full_name = (
            " ".join(filter(None, [student.last_name, student.first_name])).strip()
            or user["fullname"]
        )
        student.normalized_name = normalize_name(student.full_name)
        student.email = user.get("email")
        student.class_group = (
            ", ".join(g["name"] for g in user.get("groups", [])) or None
        )
        roster[uid] = student
        by_mssv[mssv] = student
    db.flush()
    return roster


def upsert_assignment(db, course_id, item):
    aid = positive(item["id"])
    assignment = db.scalar(
        select(Assignment).where(
            Assignment.course_id == course_id, Assignment.moodle_assign_id == aid
        )
    )
    if not assignment:
        assignment = Assignment(course_id=course_id, moodle_assign_id=aid, source="lms")
        db.add(assignment)
    assignment.moodle_cmid = item.get("cmid")
    assignment.title = item["name"]
    assignment.description_html = item.get("intro")
    assignment.max_grade = item.get("grade", 10)
    assignment.open_at = timestamp(item.get("allowsubmissionsfromdate"))
    assignment.due_at = timestamp(item.get("duedate"))
    assignment.cutoff_at = timestamp(item.get("cutoffdate"))
    for config in item.get("configs", []):
        if (
            config.get("subtype") == "assignsubmission"
            and config.get("name") == "enabled"
            and config.get("plugin") in ("file", "onlinetext")
        ):
            setattr(assignment, "allow_" + config["plugin"], int(config["value"]))
    assignment.last_synced_at = utc_now()
    db.flush()
    return assignment


def submission_content(item):
    files = [{"fileurl": url} for url in item.get("files", [])]
    html = None
    for plugin in item.get("plugins", []):
        if plugin["type"] == "file":
            for area in plugin.get("fileareas", []):
                files.extend(area.get("files", []))
        if plugin["type"] == "onlinetext":
            for field in plugin.get("editorfields", []):
                if field.get("name") == "onlinetext":
                    html = field.get("text")
    return html, files


class FileCache:
    """Stage new content until the whole Moodle response has been validated."""

    def __init__(self, directory):
        self.root = directory
        self.pending = {}

    def store(self, content):
        digest = hashlib.sha256(content).hexdigest()
        target = self.root / digest[:2] / digest
        if target in self.pending or (
            target.is_file()
            and hashlib.sha256(target.read_bytes()).hexdigest() == digest
        ):
            return target, digest, False
        staged = self.staging / digest
        staged.write_bytes(content)
        self.pending[target] = staged
        return target, digest, True

    def __enter__(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.temp = TemporaryDirectory(dir=self.root)
        self.staging = Path(self.temp.name)
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                for target, staged in self.pending.items():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    staged.replace(target)
        finally:
            self.temp.cleanup()


async def sync_files(db, sub, files, client, cache, unchanged, web):
    previous = list(
        db.scalars(
            select(SubmissionFile)
            .where(SubmissionFile.submission_id == sub.id)
            .order_by(SubmissionFile.page_order)
        )
    )
    if cache is None:
        if not unchanged:
            for row in previous:
                db.delete(row)
        return 0, False
    count = 0
    changed = len(previous) != len(files)
    for index, file in enumerate(files):
        url = file["fileurl"]
        parts = urlsplit(url)
        name = file.get("filename") or unquote(Path(parts.path).name)
        # Never persist signed URL parameters or embedded tokenpluginfile tokens.
        source = (
            None
            if "tokenpluginfile.php/" in parts.path
            else parts._replace(query="", fragment="").geturl()
        )
        row = previous[index] if index < len(previous) else None
        if (
            row
            and unchanged
            and row.source_url == source
            and row.original_filename == name
            and not web
            and sub.submitted_at
            and source
        ):
            path = Path(row.local_path)
            if (
                path.is_file()
                and hashlib.sha256(path.read_bytes()).hexdigest() == row.sha256
            ):
                continue
        content = await client.download_file(url)
        path, digest, created = cache.store(content)
        count += int(created)
        if not row:
            row = SubmissionFile(submission_id=sub.id)
            db.add(row)
        if row.sha256 != digest or row.original_filename != name:
            changed = True
            row.preprocessed_path = None
        row.original_filename = name
        row.local_path = str(path)
        row.sha256 = digest
        row.source_url = source
        row.file_size = len(content)
        row.mime_type = file.get("mimetype")
        row.page_order = index
    for row in previous[len(files) :]:
        db.delete(row)
    return count, changed


async def sync_submission(db, assignment, student, item, client, cache):
    sub = db.scalar(
        select(Submission).where(
            Submission.assignment_id == assignment.id,
            Submission.student_id == student.id,
        )
    )
    html, files = submission_content(item)
    web = "files" in item and "plugins" not in item
    if web and sub:
        html = sub.onlinetext_html
    kind = (
        "mixed"
        if files and html
        else "file"
        if files
        else "onlinetext"
        if html
        else "none"
    )
    modified = timestamp(item.get("timemodified"))
    status = {"new": "missing", "reopened": "draft", "nosubmission": "missing"}.get(
        item.get("status"), item.get("status")
    )
    if status not in ("submitted", "late", "draft", "missing"):
        raise MoodleError()
    if (
        status == "submitted"
        and modified
        and assignment.due_at
        and modified > assignment.due_at
    ):
        status = "late"
    if sub is None:
        sub = Submission(
            assignment_id=assignment.id,
            student_id=student.id,
            submission_type=kind,
            status=status,
        )
        db.add(sub)
        db.flush()
    external_id = item.get("id", sub.moodle_submission_id)
    attempt = int(item.get("attemptnumber", sub.attempt_number or 0))
    unchanged = (
        sub.moodle_submission_id == external_id
        and sub.attempt_number == attempt
        and sub.onlinetext_html == html
        and sub.submission_type == kind
        and sub.status == status
        and (web or sub.submitted_at == modified)
    )
    count, changed = await sync_files(db, sub, files, client, cache, unchanged, web)
    if changed or not unchanged:
        sub.grade_status = "ungraded"
        sub.final_grade = None
        sub.final_feedback = None
    sub.moodle_submission_id = external_id
    sub.attempt_number = attempt
    sub.submission_type = kind
    sub.status = status
    sub.onlinetext_html = html
    if not web:
        sub.submitted_at = modified
    return count


async def sync_course(db, course, client, cache):
    cid = course.moodle_course_id
    roster = sync_students(db, course.id, await client.get_enrolled_users(cid))
    response = await client.get_assignments([cid])
    if response.get("warnings"):
        raise MoodleError()
    stats = {
        "students_synced": len(roster),
        "assignments_synced": 0,
        "submissions_synced": 0,
        "files_downloaded": 0,
    }
    for group in response["courses"]:
        if positive(group["id"]) != cid:
            raise MoodleError()
        for item in group["assignments"]:
            assignment = upsert_assignment(db, course.id, item)
            stats["assignments_synced"] += 1
            aid = assignment.moodle_assign_id
            payload = await client.get_submissions(aid, cmid=assignment.moodle_cmid)
            # Moodle uses warning 3 for an assignment without submissions.
            if any(
                str(w.get("warningcode")) != "3" for w in payload.get("warnings", [])
            ):
                raise MoodleError()
            latest = {}
            for batch in payload["assignments"]:
                if positive(batch["assignmentid"]) != aid:
                    raise MoodleError()
                for entry in batch["submissions"]:
                    uid = int(entry["userid"])
                    if uid not in roster:
                        continue
                    rank = (
                        int(entry.get("attemptnumber", 0)),
                        int(entry.get("timemodified", 0)),
                    )
                    if uid not in latest or rank > latest[uid][0]:
                        latest[uid] = (rank, entry)
            for uid, (_, entry) in latest.items():
                stats["files_downloaded"] += await sync_submission(
                    db, assignment, roster[uid], entry, client, cache
                )
                stats["submissions_synced"] += 1
    course.last_synced_at = utc_now()
    db.flush()
    return stats
