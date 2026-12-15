/** Mirrors pipeline/api/schemas.py. Finding text comes from untrusted code: render it as text only. */
export type Severity = 'critical' | 'high' | 'medium' | 'low' | 'info';
export type FindingStatus = 'open' | 'dismissed' | 'all';
export type JobStatus = 'queued' | 'running' | 'ok' | 'partial' | 'failed';

export interface ScanRequest {
    target: string;
    ref?: string;
    max_tokens?: number;
    review_all?: boolean;
    rules_only?: boolean;
}

export interface ScanSummary {
    source: string;
    prefix: string;
    files: number;
    failed: number;
    reviewed: number;
    already_reviewed: number;
    rules_only: number;
    budget_exhausted: boolean;
    dependencies?: number;
    unpinned_dependencies?: number;
    tokens: number;
    cost_usd: number;
    by_severity: Partial<Record<Severity, number>>;
    errors: string[];
}

export interface Job {
    id: string;
    target: string;
    status: JobStatus;
    progress: { stage: string; done: number; total: number };
    result: ScanSummary | null;
    /** Seconds since 1970. */
    created_at?: number;
    error: string | null;
}

export interface Finding {
    id: string;
    severity: Severity;
    category: string;
    cwe: string | null;
    confidence: string;
    file: string;
    symbol: string | null;
    start_line: number;
    detector: string;
    title: string;
    fix: string;
}

export interface FindingDetail extends Finding {
    explanation: string;
    scenario: string;
    dismissed_reason: string;
    code: string | null;
}

export interface FindingFilters {
    source?: string;
    severity?: Severity;
    status?: FindingStatus;
    limit?: number;
    offset?: number;
}

export interface FindingPage {
    total: number;
    items: Finding[];
}

export interface ChatMessage {
    role: 'user' | 'assistant';
    content: string;
}

export interface ChatRequest {
    model: string;
    /** Path prefix of the repository the question is about. */
    repo?: string;
    /** What the user says about that project. */
    notes?: string;
    messages: ChatMessage[];
}

/** One tool call of the agent. Input and output can quote scanned code: render as text only. */
export interface ChatStep {
    tool: string;
    input: string;
    output: string;
    failed: boolean;
}

export interface ChatResponse {
    answer: string;
    steps: ChatStep[];
}

export interface Settings {
    hasKey: boolean;
}

export type WindowAction = 'minimize' | 'maximize' | 'close';
