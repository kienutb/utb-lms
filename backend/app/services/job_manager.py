"""Process-local grade jobs. Workers own their database sessions."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from threading import Lock
from uuid import uuid4

from fastapi import HTTPException

from ..schemas import ErrorDetail


class JobManager:
    def __init__(self):
        self._lock = Lock()
        self._jobs = {}

    def create(self, total):
        job_id = uuid4().hex
        with self._lock:
            if len(self._jobs) >= 256:
                oldest = next(
                    (
                        key
                        for key, value in self._jobs.items()
                        if value["status"] in ("completed", "failed")
                    ),
                    None,
                )
                if oldest:
                    del self._jobs[oldest]
            self._jobs[job_id] = {
                "job_id": job_id,
                "status": "queued",
                "total": total,
                "done": 0,
                "failed": 0,
                "errors": [],
            }
        return job_id

    def get(self, job_id):
        with self._lock:
            return deepcopy(self._jobs.get(job_id))

    def run(self, job_id, ids, worker, concurrency):
        with self._lock:
            job = self._jobs[job_id]
            job["status"] = "running"
        try:
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                pending = {pool.submit(worker, key): key for key in ids}
                for task in as_completed(pending):
                    error = task.exception()
                    with self._lock:
                        job["done"] += 1
                        if error is not None:
                            message = "Không thể chấm bài."
                            if isinstance(error, HTTPException) and isinstance(
                                error.detail, ErrorDetail
                            ):
                                message = error.detail.message
                            job["failed"] += 1
                            job["errors"].append(
                                {"submission_id": pending[task], "message": message}
                            )
        finally:
            with self._lock:
                job["status"] = (
                    "failed"
                    if job["done"] != job["total"] or job["failed"] == job["total"] > 0
                    else "completed"
                )


jobs = JobManager()
