"""Request and response models. Finding text comes from untrusted source code and an LLM that read it:
a client must render it as text, never as HTML."""
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ..shared.constants import DEFAULT_LLM_MODEL, SCAN_DEFAULT_TOKEN_BUDGET, SCAN_MAX_FILES

Severity = Literal["critical", "high", "medium", "low", "info"]
Kind = Literal["vulnerability", "bug"]
FindingStatus = Literal["open", "dismissed", "all"]


class ScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: str = Field(min_length=1, max_length=1000, description="GitHub URL, or a folder or .zip on the server")
    ref: Optional[str] = Field(default=None, max_length=200, pattern=r"^[A-Za-z0-9._/][A-Za-z0-9._/-]*$")
    model: Literal["openai_gpt_4_1_mini", "openai_gpt_4_1_nano"] = DEFAULT_LLM_MODEL
    max_tokens: int = Field(default=SCAN_DEFAULT_TOKEN_BUDGET, ge=0, le=5_000_000)
    max_files: int = Field(default=SCAN_MAX_FILES, ge=1, le=SCAN_MAX_FILES)
    review_all: bool = False
    rules_only: bool = False
    include_docs: bool = False
    check_dependencies: bool = True


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20_000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: Literal["openai_gpt_4_1_mini", "openai_gpt_4_1_nano"] = DEFAULT_LLM_MODEL
    repo: Optional[str] = Field(default=None, max_length=300, pattern=r"^[^\r\n`]+$",
                                description="Scanned repository the question is about (its path prefix)")
    notes: Optional[str] = Field(default=None, max_length=2000, description="What the user says about the project")
    messages: List[ChatMessage] = Field(min_length=1, max_length=20)


class ChatStep(BaseModel):
    """One tool call the agent made. Input and output can quote scanned code: render as text only."""
    tool: str
    input: str
    output: str
    failed: bool = False


class ChatResponse(BaseModel):
    answer: str
    steps: List[ChatStep] = []


class Progress(BaseModel):
    stage: str
    done: int = 0
    total: int = 0


class ScanSummary(BaseModel):
    source: str
    prefix: str
    commit: str
    files: int
    ingested: int
    unchanged: int
    failed: int
    removed: int
    reviewed: int
    already_reviewed: int
    rules_only: int
    truncated: bool
    budget_exhausted: bool
    dependencies: int = 0
    unpinned_dependencies: int = 0
    tokens: int
    cost_usd: float
    by_severity: dict
    errors: List[str]


class Job(BaseModel):
    id: str
    target: str
    status: Literal["queued", "running", "ok", "partial", "failed"]
    progress: Progress
    created_at: float
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    result: Optional[ScanSummary] = None
    error: Optional[str] = None


class Finding(BaseModel):
    id: str
    severity: str
    kind: str
    category: str
    cwe: Optional[str] = None
    confidence: str
    file: str
    symbol: Optional[str] = None
    start_line: int
    end_line: int
    detector: str
    status: str
    title: str
    fix: str


class FindingDetail(Finding):
    explanation: str
    scenario: str
    evidence: str
    dismissed_reason: str = ""
    code: Optional[str] = None


class FindingPage(BaseModel):
    total: int
    items: List[Finding]
