"""FastAPI app: start or stop a scan, follow it, read the findings, ask about them.

Run with `python -m pipeline.cli serve`. Every route except /health and /ready needs the X-API-Key header."""
import asyncio
import logging
import os
import secrets
import threading
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from neo4j.exceptions import DriverError, Neo4jError
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..document_sources.errors import SourceError
from ..graphdb.db import create_graph_database_connection
from ..ingestion.scan import classify_target
from ..retrievals.retrieve import get_neo4j_credentials
from . import chat, queries
from .jobs import JobRunner, QueueFull
from .schemas import ChatRequest, ChatResponse, FindingDetail, FindingPage, FindingStatus, Job, Kind, ScanRequest, Severity

logger = logging.getLogger(__name__)

MIN_KEY_LENGTH = 16
_PLACEHOLDER_KEY = "change-me-to-a-long-random-string"


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


async def _unless_disconnected(request: Request, work):
    """Runs `work`, cancelling it when the client goes away: a stopped question must not keep spending tokens."""
    task = asyncio.create_task(work)
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=0.5)
            if not task.done() and await request.is_disconnected():
                raise ApiError(499, "cancelled", "The client stopped waiting")
        return task.result()
    finally:
        task.cancel()


def create_app(api_key: Optional[str] = None, runner: Optional[JobRunner] = None, graph=None) -> FastAPI:
    api_key = api_key or os.getenv("API_KEY", "")
    if len(api_key) < MIN_KEY_LENGTH or api_key == _PLACEHOLDER_KEY:
        raise RuntimeError(f"Set API_KEY in pipeline/.env to a random string of {MIN_KEY_LENGTH}+ characters")
    runner = runner or JobRunner()
    state = {"graph": graph}
    lock = threading.Lock()

    def get_graph():
        with lock:
            if state["graph"] is None:
                state["graph"] = create_graph_database_connection(get_neo4j_credentials())
            return state["graph"]

    header = APIKeyHeader(name="X-API-Key", auto_error=False)

    def require_key(key: Optional[str] = Depends(header)):
        if not key or not secrets.compare_digest(key.encode(), api_key.encode()):
            raise ApiError(401, "unauthorized", "Missing or wrong X-API-Key")

    @asynccontextmanager
    async def lifespan(app):
        yield
        runner.shutdown()

    app = FastAPI(title="CodeSentinel", version="0.1.0", lifespan=lifespan)
    api = APIRouter(dependencies=[Depends(require_key)])

    @app.exception_handler(ApiError)
    async def api_error(request: Request, e: ApiError):
        return _error(e.status, e.code, e.message)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, e: HTTPException):
        return _error(e.status_code, "http_error", str(e.detail))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, e: RequestValidationError):
        message = "; ".join(f"{'.'.join(str(p) for p in err['loc'][1:])}: {err['msg']}" for err in e.errors())
        return _error(422, "invalid_request", message)

    @app.exception_handler(Neo4jError)
    @app.exception_handler(DriverError)
    async def database_error(request: Request, e: Exception):
        logger.error(f"Database error on {request.url.path}: {e}")
        return _error(503, "database_unavailable", "The graph database could not answer")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        try:
            get_graph().query("RETURN 1")
        except Exception as e:
            logger.error(f"Not ready: {e}")
            raise ApiError(503, "database_unavailable", "Neo4j is not reachable")
        return {"status": "ready"}

    @api.post("/scans", status_code=202, response_model=Job)
    def start_scan(request: ScanRequest):
        try:
            classify_target(request.target, request.ref, restrict_local=True)
        except SourceError as e:
            raise ApiError(403 if e.code == "path_not_allowed" else 400, e.code, e.message)
        except (OSError, ValueError):
            raise ApiError(400, "invalid_url", "The target is neither a GitHub URL nor a usable path")
        try:
            return runner.submit(request)
        except QueueFull:
            raise ApiError(429, "queue_full", "Too many scans are waiting")

    @api.get("/scans", response_model=List[Job])
    def list_scans():
        return runner.list()

    def job_or_404(job_id: str) -> Job:
        job = runner.get(job_id)
        if not job:
            raise ApiError(404, "not_found", "No such scan (jobs are forgotten when the server restarts)")
        return job

    @api.get("/scans/{job_id}", response_model=Job)
    def scan_status(job: Job = Depends(job_or_404)):
        return job

    def filters(
        severity: Optional[Severity] = None, kind: Optional[Kind] = None, status: FindingStatus = "open",
        file: Optional[str] = Query(None, max_length=1000), limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0, le=1_000_000),
    ) -> dict:
        return {"severity": severity, "kind": kind, "status": status, "file": file, "limit": limit, "offset": offset}

    @api.delete("/scans/{job_id}", status_code=204)
    def stop_scan(job: Job = Depends(job_or_404)):
        """Asks a scan to stop. It does so after the file it is working on."""
        runner.cancel(job.id)

    @api.get("/scans/{job_id}/findings", response_model=FindingPage)
    def scan_findings(job: Job = Depends(job_or_404), where: dict = Depends(filters)):
        """Findings currently stored for the scanned repository."""
        if not job.result:
            raise ApiError(409, "not_finished", f"The scan is {job.status}")
        return queries.find(get_graph(), job.result.prefix, **where)

    @api.get("/findings", response_model=FindingPage)
    def list_findings(source: Optional[str] = Query(None, max_length=300, description="e.g. owner/repo"),
                      where: dict = Depends(filters)):
        return queries.find(get_graph(), source, **where)

    @api.get("/findings/{finding_id}", response_model=FindingDetail)
    def get_finding(finding_id: str):
        finding = queries.detail(get_graph(), finding_id)
        if not finding:
            raise ApiError(404, "not_found", "No such finding")
        return finding

    @api.post("/chat", response_model=ChatResponse)
    async def ask(request: ChatRequest, http: Request):
        try:
            return await _unless_disconnected(http, chat.answer(request))
        except (ApiError, Neo4jError, DriverError):
            raise
        except Exception as e:
            logger.error(f"Chat failed: {e}", exc_info=True)
            raise ApiError(502, "chat_failed", "The model could not answer, see the server log")

    app.include_router(api)
    return app
