"""Background scan jobs, kept in memory: a restart forgets them (findings stay in Neo4j).

One worker thread, so scans run one at a time: each one rebuilds the call links of the whole database.
The thread has its own event loop, so a scan's blocking work never stalls API requests."""
import asyncio
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from typing import Dict, List, Optional

from ..document_sources.errors import SourceError
from ..ingestion.scan import ScanOptions, scan
from ..retrievals.retrieve import get_neo4j_credentials
from .schemas import Job, Progress, ScanRequest, ScanSummary

logger = logging.getLogger(__name__)

MAX_PENDING = 10
MAX_KEPT = 100
ACTIVE = ("queued", "running")


class QueueFull(Exception):
    pass


class Cancelled(Exception):
    pass


class JobRunner:
    def __init__(self):
        self._jobs: Dict[str, Job] = {}
        self._lock = threading.Lock()
        self._cancelled: set = set()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scan")

    def submit(self, request: ScanRequest) -> Job:
        with self._lock:
            if sum(j.status in ACTIVE for j in self._jobs.values()) >= MAX_PENDING:
                raise QueueFull()
            finished = [j.id for j in self._jobs.values() if j.status not in ACTIVE]
            for job_id in finished[:max(0, len(self._jobs) - MAX_KEPT + 1)]:
                del self._jobs[job_id]
            job = Job(id=uuid.uuid4().hex, target=request.target, status="queued",
                      progress=Progress(stage="queued"), created_at=time.time())
            self._jobs[job.id] = job
            snapshot = job.model_copy(deep=True)
        self._pool.submit(self._run, job.id, request)
        return snapshot

    def get(self, job_id: str) -> Optional[Job]:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.model_copy(deep=True) if job else None

    def list(self) -> List[Job]:
        with self._lock:
            return [j.model_copy(deep=True) for j in reversed(self._jobs.values())]

    def cancel(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job.status in ACTIVE:
                self._cancelled.add(job_id)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _update(self, job_id: str, **changes) -> None:
        with self._lock:
            job = self._jobs[job_id]
            for name, value in changes.items():
                setattr(job, name, value)

    def _progress(self, job_id: str, stage: str, done: int, total: int) -> None:
        """The scan reports between files, so this is where a stop request takes effect."""
        if job_id in self._cancelled:
            raise Cancelled()
        self._update(job_id, progress=Progress(stage=stage, done=done, total=total))

    def _run(self, job_id: str, request: ScanRequest) -> None:
        self._update(job_id, status="running", started_at=time.time())
        options = ScanOptions(
            ref=request.ref, token_budget=request.max_tokens, max_files=request.max_files,
            review_all=request.review_all, rules_only=request.rules_only, include_docs=request.include_docs,
            check_dependencies=request.check_dependencies,
            restrict_local=True,
            on_progress=lambda stage, done, total: self._progress(job_id, stage, done, total),
        )
        try:
            if job_id in self._cancelled:
                raise Cancelled()
            result = asyncio.run(scan(request.target, request.model, get_neo4j_credentials(), options))
            summary = ScanSummary(**{**asdict(result), "by_severity": result.by_severity})
            self._update(job_id, status=result.status, result=summary, progress=Progress(stage="finished"),
                         finished_at=time.time())
        except Cancelled:
            self._update(job_id, status="failed", error="Stopped by you", finished_at=time.time())
        except SourceError as e:
            self._update(job_id, status="failed", error=f"{e.code}: {e.message}", finished_at=time.time())
        except Exception as e:
            # Messages of other errors can carry connection details: they go to the log only.
            logger.error(f"Scan job {job_id} failed: {e}", exc_info=True)
            self._update(job_id, status="failed", error=f"{type(e).__name__}: see the server log",
                         finished_at=time.time())
