from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .errors import ErrorCode, MediaPullerError
from .models import JobRecord, JobStatus, utc_now


def new_job_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{uuid.uuid4().hex[:10]}"


class JobStore:
    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.jobs_dir = state_dir / "jobs"
        self.database = state_dir / "jobs.sqlite3"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS jobs (
                        id TEXT PRIMARY KEY,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        platform TEXT NOT NULL,
                        backend TEXT NOT NULL,
                        target TEXT NOT NULL,
                        output_dir TEXT NOT NULL,
                        status TEXT NOT NULL,
                        options_json TEXT NOT NULL,
                        log_path TEXT NOT NULL,
                        error_code TEXT,
                        message TEXT,
                        exit_code INTEGER
                    )
                    """
                )

    def job_dir(self, job_id: str) -> Path:
        return self.jobs_dir / job_id

    def create(
        self,
        *,
        platform: str,
        backend: str,
        target: str,
        output_dir: Path,
        options: dict,
    ) -> JobRecord:
        job_id = new_job_id()
        now = utc_now()
        job_dir = self.job_dir(job_id)
        job_dir.mkdir(parents=True, exist_ok=False)
        record = JobRecord(
            id=job_id,
            created_at=now,
            updated_at=now,
            platform=platform,
            backend=backend,
            target=target,
            output_dir=str(output_dir),
            status=JobStatus.PLANNED.value,
            options=options,
            log_path=str(job_dir / "backend.log"),
        )
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO jobs (
                        id, created_at, updated_at, platform, backend, target,
                        output_dir, status, options_json, log_path
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.id,
                        record.created_at,
                        record.updated_at,
                        record.platform,
                        record.backend,
                        record.target,
                        record.output_dir,
                        record.status,
                        json.dumps(record.options, ensure_ascii=False, sort_keys=True),
                        record.log_path,
                    ),
                )
        return record

    def update(
        self,
        job_id: str,
        *,
        status: JobStatus,
        error_code: str | None = None,
        message: str | None = None,
        exit_code: int | None = None,
    ) -> JobRecord:
        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE jobs
                       SET updated_at = ?, status = ?, error_code = ?, message = ?, exit_code = ?
                     WHERE id = ?
                    """,
                    (utc_now(), status.value, error_code, message, exit_code, job_id),
                )
                if cursor.rowcount != 1:
                    raise MediaPullerError(
                        ErrorCode.JOB_NOT_FOUND, f"Job not found: {job_id}"
                    )
        return self.get(job_id)

    def get(self, job_id: str) -> JobRecord:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
        if row is None:
            raise MediaPullerError(ErrorCode.JOB_NOT_FOUND, f"Job not found: {job_id}")
        return self._from_row(row)

    def list(self, limit: int = 20) -> list[JobRecord]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [self._from_row(row) for row in rows]

    @staticmethod
    def _from_row(row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            id=row["id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            platform=row["platform"],
            backend=row["backend"],
            target=row["target"],
            output_dir=row["output_dir"],
            status=row["status"],
            options=json.loads(row["options_json"]),
            log_path=row["log_path"],
            error_code=row["error_code"],
            message=row["message"],
            exit_code=row["exit_code"],
        )
