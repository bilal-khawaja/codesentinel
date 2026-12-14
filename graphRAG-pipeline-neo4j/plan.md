# CodeSentinel Plan

## 0. Progress

Update this table with every change.

| Step | Work | Status |
|------|------|--------|
| 0 | LLM provider: OpenAI, `gpt-4.1-mini` / `gpt-4.1-nano` only | done (not committed) |
| 1 | Refactor: bug fixes, dead code removal | done (not committed) |
| 2 | Clean logs: quiet terminal, findings report, full log in file | done, offline tests only; live run pending |
| 3 | Scan sources: URL parser, fetch, safe extract, walker + tests | done (not committed) |
| 4 | `name_prefix` + `defer_finalize` refactor | done (not committed) |
| 5 | `scan_source` orchestrator, caps, budget, CLI | done, live run on local Neo4j (not committed) |
| 6 | Thin FastAPI: start scan, status, findings | not started |
| 7 | Basic UI: findings page | not started |
| 8 | Sessions: store, history, scope filters, chat | not started |
| 9 | Full API + UI | not started |
| 10 | Secrets + dependency scan | not started |

## LLM and embedding providers

- **LLM: OpenAI only.** `gpt-4.1-mini` (default) or `gpt-4.1-nano`. No larger models: `get_llm` rejects any other name. Needs a valid API key in `pipeline/.env` (the previous key expired).
- **Embeddings:** local `fastembed` (`BAAI/bge-small-en-v1.5`), no API key, no cost.

## 1. Where we are

| Have | Missing |
|------|---------|
| GraphRAG pipeline: ingest, chunk, embed, communities, retrieval (`pipeline/ingestion`, `retrievals`) | Way to pull a whole repo or project folder in |
| Python parse (tree-sitter), call/import linking, vuln + bug review, findings in Neo4j (`code_parsing`, `code_analysis`) | Broad-scale scan: orchestration, budgets, repo-level report |
| Findings agent tools (`retrievals/findings.py`) | Per-chat session state |
| Offline tests + deepeval harness | HTTP API (no entrypoint today, pipeline is a library) |
| | UI |

Build order: **Refactor and logs -> Scan skill -> thin FastAPI -> basic UI -> Sessions and chat.** Each layer is usable and testable before the next exists. The phase sections below keep their original numbering; the order of work is the one in section 6.

---

## 2. Phase 1: Repo and folder scan skill

Goal: give a GitHub URL or a local folder, get every file ingested and analyzed, plus one repo-level report.

### 2.1 Sources (`pipeline/document_sources/`)

- `github_repo.py`
  - `parse_github_url(url)` -> `(owner, repo, ref, subpath)`. Accept `/tree/<ref>/<path>`, `.git`, `git@`. Reject non-`github.com` hosts.
  - `fetch_repo(url, token=None, ref=None)`: tarball via `api.github.com/repos/o/r/tarball/<ref>`, streamed, size-capped, safe-extracted into a fresh temp dir (reject `..`, absolute paths, symlinks). Fallback `git clone --depth 1`. Record resolved commit SHA.
  - `GITHUB_TOKEN` in `.env` enables private repos and higher rate limit. Never logged.
- `local_folder.py`
  - `resolve_folder(path)` against an allowlist of roots (`SCAN_ALLOWED_ROOTS`). Resolve symlinks, refuse anything outside. Also accept uploaded `.zip` through the same safe-extract.
- `file_walker.py` (shared)
  - `iter_files(root, include_ext, max_file_bytes)`: honor `.gitignore`; skip `.git`, `node_modules`, `venv`, `dist`, `build`, binaries, lockfiles, minified, files > 1 MB. Sorted output.

### 2.2 Orchestrator (`pipeline/ingestion/scan.py`)

`scan_source(source, model, credentials, options) -> ScanResult`

1. Fetch or resolve, walk files.
2. Namespace names as `owner/repo/<path>` (local folders: `local/<folder>/<path>`). Add `name_prefix` to `ingest()` so same-named files across repos do not collide.
3. **Fix per-file cost.** `ingest()` currently runs link, indexes, entity embeddings, communities per file. Add `defer_finalize=True`: per file do parse, chunk, embed, write only. Then run link + indexes + communities **once** at the end.
4. Bounded concurrency (`asyncio.Semaphore`) for LLM and embedding calls. Per-file errors are collected, never fatal.
5. Triage so LLM spend scales sensibly: rule scan on every file first; LLM review only on risky units (`review_all=False` default for scans); stop at a token budget and report partial.
6. Incremental re-scan for free through existing content hash. Optional: mark files removed from the repo as deleted (match by prefix).
7. Hard caps: file count, file size, tarball size, token budget. Exceeding one stops cleanly with a partial report.

### 2.3 Scan model (`pipeline/ingestion/models.py`)

`ScanResult`: source, commit SHA, counts (ingested / skipped / failed / analyzed), findings by severity and kind, top risky files, token usage, errors, `status` (`ok | partial | failed`).

### 2.4 Broader issue coverage (after core works)

- Secrets scan (regex + entropy rules in `code_analysis/rules.py`).
- Dependency manifests (`requirements.txt`, `pyproject.toml`) checked against OSV.
- Docs (`README`, `docs/`) go through the existing text path. Everything else skipped by default; `include_ext` is the knob.
- More languages = add a `LanguageSpec` (JS/TS first).

### 2.5 Security of the scanner itself

- Repo content is untrusted data. Never executed. Paths passed as arguments only.
- Safe extract guard, temp dir removed in `finally`.
- Prompt injection: repo code reaches the reviewer and summarizer. Keep file content delimited as data in prompts (`untrusted()` already exists in `findings.py`; verify the reviewer path uses it).
- SSRF: only `github.com` and `api.github.com`, reuse `assert_public_http_url`.

### 2.6 Tests

- Offline: URL parser (all shapes, bad hosts), malicious-tar fixture, walker filters, caps, `defer_finalize` equals non-deferred result.
- Mocked `requests` for tarball and clone fallback.
- Fixture repo with planted vulns; assert recall and precision. Extends `samples/vulnerable_app.py`.
- One live integration test on a tiny public repo, skipped by default.

**Done when:** `just scan <url|path>` ingests a mid-size repo and prints a ranked findings report; re-run is near-instant.

---

## 3. Phase 2: Session handling

Today the graph is global and the retriever has no chat memory. Need clear separation:

| Concept | Lifetime | Stored in |
|---------|----------|-----------|
| **Source** (ingested repo/folder) | Shared, long-lived, keyed `owner/repo@sha` | Neo4j (existing) |
| **Scan job** | Per run | SQL store |
| **Session** (chat) | Per conversation | SQL store |

Sessions do not own graph data. They hold a **scope** (which sources they are looking at) and message history. This avoids duplicating a repo per chat and keeps re-scan incremental.

### 3.1 Store

- SQLite via SQLAlchemy async to start (`pipeline/sessions/`). Swap to Postgres by connection string.
- Tables:
  - `sessions(id, owner, title, created_at, last_active, scope_json, model, status)`
  - `messages(id, session_id, role, content, tool_calls_json, citations_json, created_at)`
  - `scan_jobs(id, session_id, source, status, progress_json, result_json, created_at, finished_at, error)`
- Neo4j stays for graph only. Do not put chat history in the graph.

### 3.2 Behavior

- `create_session(scope?)`, `get`, `list`, `delete` (delete cascades messages and jobs, not graph data).
- Agent turn: load history, trim to a token window (keep system, last N turns, summary of the older part), run the pydantic-ai agent with `message_history`, persist user and assistant messages including tool calls and cited chunk or finding ids.
- Scope filter: retrievers and findings tools take `source_ids` so answers are limited to the session scope. Add the parameter to `retrieve()` and `findings.py`.
- Concurrency: per-session lock so two requests do not interleave a history. Different sessions run in parallel.
- Expiry: idle TTL cleanup task.
- Ownership: every query filtered by `owner`; an id from another owner returns 404.

### 3.3 Tests

- History persists and replays across turns; window trimming; scope filtering; cross-owner isolation; concurrent turns on one session serialize.

**Done when:** two sessions with different scopes ask the same question and get different, correctly cited answers, and history survives a restart.

---

## 4. Phase 3: FastAPI

New package `api/` (thin layer: validation, auth, wiring; no business logic).

```
api/
  main.py          app factory, lifespan (Neo4j + DB init, shutdown), CORS
  deps.py          get_db, get_graph, get_current_user, get_session_or_404
  auth.py          API-key auth to start (header), pluggable later
  schemas.py       pydantic request/response models
  routers/
    sessions.py
    chat.py
    scans.py
    findings.py
    health.py
  jobs.py          background job runner + progress pub/sub
```

### 4.1 Routes

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/sessions` | create session (optional scope, model) |
| GET | `/sessions` | list own sessions |
| GET | `/sessions/{id}` | session + scope |
| DELETE | `/sessions/{id}` | delete session |
| GET | `/sessions/{id}/messages` | history |
| POST | `/sessions/{id}/chat` | ask; streams tokens (SSE) |
| POST | `/sessions/{id}/scans` | start scan from GitHub URL, folder path, or zip upload -> `202` + job id |
| GET | `/scans/{job_id}` | status + progress |
| GET | `/scans/{job_id}/events` | SSE progress stream |
| DELETE | `/scans/{job_id}` | cancel |
| GET | `/sources` | ingested sources |
| GET | `/findings` | filter by source, severity, kind, file; paginated |
| GET | `/findings/{id}` | detail with code context |
| POST | `/findings/{id}/dismiss` | mark dismissed with reason |
| GET | `/sources/{id}/report` | repo-level summary |
| GET | `/health`, `/ready` | liveness; readiness checks Neo4j + DB |

### 4.2 Design rules

- Long work (scan) never blocks a request: return `202`, run in a background task, persist progress, stream via SSE. In-process runner first (asyncio tasks + job table); move to a real queue (arq/Celery) only if multi-worker is needed. Jobs left `running` at startup are marked `failed`.
- Blocking Neo4j and embedding calls stay in `asyncio.to_thread`, as the pipeline already does.
- Input validation: URL host allowlist, folder path against `SCAN_ALLOWED_ROOTS`, upload size cap, model name allowlist.
- Consistent error shape `{error: {code, message}}`; no stack traces or tokens in responses.
- Rate limit per key on `/chat` and `/scans`; cap concurrent scans per owner.
- Config via env (`pydantic-settings`): DB URL, Neo4j, allowed roots, caps, CORS origins.
- OpenAPI schema is the contract the UI builds against; generate a typed client from it.

### 4.3 Tests

- `httpx.AsyncClient` against the app with a faked graph and fake LLM: auth, 404 on foreign session, scan lifecycle (start, progress, cancel), SSE order, validation rejects (bad host, path escape, oversize zip).

**Done when:** the whole flow (create session, scan a repo, chat about findings) works with `curl` alone.

---

## 5. Phase 4: UI

Starts only once the OpenAPI contract is stable.

- Stack: React + Vite + TypeScript, generated API client, TanStack Query. (Streamlit is an acceptable throwaway if a demo is needed sooner.)
- Screens:
  1. **Sessions sidebar**: list, new, delete.
  2. **Scan panel**: URL / folder / zip input, live progress, per-file failures.
  3. **Chat**: streaming answers with clickable finding and code citations.
  4. **Findings table**: filter by severity, kind, file; detail drawer with code and call context; dismiss.
  5. **Repo report**: risk level, top files, severity breakdown.
  6. Optional: graph view of a symbol's neighbors.
- Auth: API key entry to start.

---

## 6. Order and effort

Status of each step is tracked in section 0.

| # | Work | Rough size |
|---|------|-----------|
| 1 | Refactor: bug fixes, dead code removal | small |
| 2 | Clean logs and findings report | small |
| 3 | URL parser, fetch, safe extract, walker + tests | small |
| 4 | `name_prefix` + `defer_finalize` refactor, keep current tests green | medium |
| 5 | `scan_source` orchestrator, caps, budget, CLI | medium |
| 6 | Thin FastAPI (scan, status, findings), keyed by scan job id | small |
| 7 | Basic findings UI | medium |
| 8 | Session store + history + scope filters | medium |
| 9 | Full FastAPI routes, job runner, SSE, remaining screens | medium |
| 10 | Secrets + dependency scan | small each |

## 7. Open decisions

1. Languages beyond Python for v1 (JS/TS)?
2. Private repos via token in v1, or public only?
3. Auth beyond a static API key (per-user accounts)?
4. SQLite vs Postgres from day one (SQLite fine for single instance)?
5. LLM analysis default: every file, or risky units only (recommend risky only)?
6. Single-user local tool, or multi-user hosted? This drives auth, quotas, isolation, and whether to build a real queue.
