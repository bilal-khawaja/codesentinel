"""Scan a whole repository or project folder: fetch, walk, ingest, link once, analyze, report.

LLM tokens are spent in the analysis step, riskiest files first, and stop at a token budget: files past it
still get the free rule scan and are reviewed by a later run. Unchanged files are not reviewed again."""
import asyncio
import hashlib
import logging
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, List, Optional

from ..code_analysis.analyzer import AnalysisReport, FileSummary, risk_level
from ..code_analysis.context import SymbolContext, build_units, findings_in_unit, needs_review
from ..code_analysis.dependencies import RULE_ID as DEPENDENCY_RULE, check_dependencies, is_manifest, parse_manifest, read_packages
from ..code_analysis.models import SEVERITY_ORDER
from ..code_analysis.rules import scan_source as run_rules
from ..code_analysis.secrets import RULE_ID as SECRET_RULE, is_scannable, scan_secrets
from ..code_analysis.store import save_analysis, save_packages
from ..code_parsing.extractor import extract
from ..code_parsing.language_spec import LANGUAGE_SPECS, get_spec_for_path
from ..document_sources.errors import SourceError
from ..document_sources.file_walker import ScanFile, default_include_ext, walk_files
from ..document_sources.github_repo import fetched_repo, parse_github_url
from ..document_sources.local_folder import allowed_roots, resolve_folder, unpacked_zip
from ..graphdb.db import Neo4jCredentials, create_graph_database_connection
from ..graphdb.graphDB_dataAccess import graphDBdataAccess
from ..llm_setup.llm import get_llm
from ..llm_setup.metrics import calculate_cost
from ..shared.constants import (
    ALLOWED_LLM_MODELS, CODE_REVIEW_SYSTEM_PROMPT, DEFAULT_EMBEDDING_MODEL, DEFAULT_EMBEDDING_PROVIDER,
    DEFAULT_LLM_MODEL, SCAN_DEFAULT_TOKEN_BUDGET, SCAN_MAX_FILE_BYTES, SCAN_MAX_FILES,
)
from ..shared.logging_setup import progress
from .ingest import _analyze_if_stale, _hash_file, finalize_graph, ingest

logger = logging.getLogger(__name__)

RULES_ONLY_MODEL = "rules-only"

# Rough token cost of the LLM review, for --dry-run. Characters / 4 is close enough for code.
_CHARS_PER_TOKEN = 4
_OUTPUT_TOKENS_PER_UNIT = 400
_PROMPT_OVERHEAD_TOKENS = 150
_VERIFY_FACTOR = 1.3
_SUMMARY_TOKENS_PER_FILE = 500
# Lock files of large projects pass the 1 MB cap on source files.
_MAX_MANIFEST_BYTES = 10 * 1024 * 1024

SET_SCOPE = """
MATCH (e:__Entity__ {sourceType: 'code'}) WHERE e.file STARTS WITH $prefix
SET e.scope = $scope
"""
# Ingest and linking match entities by id: without this index every match reads all entities.
CREATE_ENTITY_INDEX = "CREATE INDEX IF NOT EXISTS FOR (e:__Entity__) ON (e.id)"
DELETE_RULE_FINDINGS = """
MATCH (f:Finding {rule_id: $rule}) WHERE f.file STARTS WITH $prefix
DETACH DELETE f
"""
LIST_DOCUMENTS = "MATCH (d:Document) WHERE d.fileName STARTS WITH $prefix RETURN d.fileName AS name"
DELETE_DOCUMENT = "MATCH (d:Document {fileName: $name}) DETACH DELETE d"
ANALYZED_STATE = """
MATCH (m:__Entity__ {type: 'Module'}) WHERE m.id STARTS WITH $prefix
RETURN m.id AS file, m.analyzed_hash AS hash, m.analysis_model AS model
"""
OPEN_FINDINGS = """
MATCH (f:Finding) WHERE f.file STARTS WITH $prefix AND f.status = 'open'
RETURN f.id AS id, f.severity AS severity, f.file AS file, f.start_line AS start_line,
       f.title AS title, f.fix AS fix
"""


@dataclass
class ScanOptions:
    ref: Optional[str] = None
    token_budget: int = SCAN_DEFAULT_TOKEN_BUDGET
    max_files: int = SCAN_MAX_FILES
    review_all: bool = False
    rules_only: bool = False
    include_docs: bool = False
    summarize: bool = False
    communities: bool = False
    # Sends package names and versions to osv.dev.
    check_dependencies: bool = True
    # True for callers that do not own this machine (the API): local paths must be under SCAN_ALLOWED_ROOTS.
    restrict_local: bool = False
    on_progress: Optional[Callable[[str, int, int], None]] = None


@dataclass
class Source:
    root: Path
    scan_root: Path
    prefix: str
    label: str
    commit: str = ""
    # Stored names under this are expected to be in the walk; others under it were removed from the source.
    subpath: str = ""


@dataclass
class ScanResult:
    source: str
    prefix: str
    commit: str = ""
    status: str = "ok"
    files: int = 0
    ingested: int = 0
    unchanged: int = 0
    failed: int = 0
    removed: int = 0
    reviewed: int = 0
    already_reviewed: int = 0
    rules_only: int = 0
    truncated: bool = False
    budget_exhausted: bool = False
    dependencies: int = 0
    unpinned_dependencies: int = 0
    skipped: dict = field(default_factory=dict)
    tokens: int = 0
    cost_usd: float = 0.0
    findings: list = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    @property
    def by_severity(self) -> dict:
        counts = Counter(f["severity"] for f in self.findings)
        return {s: counts[s] for s in SEVERITY_ORDER if counts[s]}


@dataclass
class Estimate:
    source: str
    files: int
    code_files: int
    lines: int
    units: int
    reviewed_units: int
    rule_findings: int
    tokens: int
    cost_usd: Optional[float]
    truncated: bool
    skipped: dict


def _local_prefix(path: Path) -> str:
    """Readable and unique: two folders with the same name must not prune each other's files."""
    digest = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:6]
    return f"local/{path.stem}-{digest}"


def classify_target(target: str, ref: Optional[str] = None, restrict_local: bool = False) -> str:
    """"folder", "zip" or "github". Raises SourceError for anything else, or a path the caller may not read.
    Fetches nothing."""
    # A network path would make Windows contact that host just by testing whether it exists.
    if restrict_local and target.strip().startswith(("\\\\", "//")):
        raise SourceError("path_not_allowed", "Network paths are not allowed")
    path = Path(target).expanduser()
    if path.is_dir():
        resolve_folder(target, allow_any=not restrict_local)
        return "folder"
    if path.is_file() and path.suffix.lower() == ".zip":
        if restrict_local and not any(path.resolve().is_relative_to(r) for r in allowed_roots()):
            raise SourceError("path_not_allowed", "Zip file is outside the allowed scan roots")
        return "zip"
    if path.exists():
        raise SourceError("invalid_url", "A scan needs a folder, a .zip file or a GitHub URL")
    parse_github_url(target, ref)
    return "github"


@contextmanager
def open_source(target: str, ref: Optional[str] = None, restrict_local: bool = False) -> Iterator[Source]:
    """A local folder, a .zip file, or a GitHub URL. Temporary copies are removed on exit."""
    kind = classify_target(target, ref, restrict_local)
    path = Path(target).expanduser()
    if kind == "folder":
        folder = path.resolve()
        yield Source(folder, folder, _local_prefix(folder), str(folder))
    elif kind == "zip":
        with unpacked_zip(target) as root:
            yield Source(root, root, _local_prefix(path.resolve()), str(path.resolve()))
    else:
        with fetched_repo(target, ref) as repo:
            yield Source(repo.repo_root, repo.scan_root, repo.name_prefix, repo.ref.full_name,
                         repo.commit_sha, repo.ref.subpath)


def _walk(source: Source, options: ScanOptions):
    code = tuple(e for spec in LANGUAGE_SPECS for e in spec.extensions)
    return walk_files(source.scan_root, include_ext=default_include_ext() if options.include_docs else code,
                      max_files=options.max_files)


def _stored_name(source: Source, file: ScanFile) -> str:
    return f"{source.prefix}/{file.path.resolve().relative_to(source.root.resolve()).as_posix()}"


def _read(file: ScanFile) -> str:
    return file.path.read_text(encoding="utf-8", errors="replace")


def _risk_order(files: List[ScanFile]) -> List[ScanFile]:
    """Most severe rule hits first, so a token budget is spent where it matters."""
    def key(file):
        try:
            source = _read(file)
            findings = run_rules(source, file.rel, extract(source, get_spec_for_path(str(file.path))))
        except Exception as e:
            logger.debug(f"Triage of {file.rel} failed: {e}")
            findings = []
        worst = min((SEVERITY_ORDER.index(f.severity) for f in findings), default=len(SEVERITY_ORDER))
        return worst, -len(findings), file.rel

    return sorted(files, key=key)


def estimate(target: str, model: str = DEFAULT_LLM_MODEL, options: Optional[ScanOptions] = None) -> Estimate:
    """What a scan would cost. No Neo4j and no LLM calls. Call context is unknown here, so the estimate
    is approximate."""
    options = options or ScanOptions()
    with open_source(target, options.ref) as source:
        walk = _walk(source, options)
        units_total = reviewed = lines = rules = code_files = 0
        input_tokens = output_tokens = 0
        system_tokens = len(CODE_REVIEW_SYSTEM_PROMPT) // _CHARS_PER_TOKEN + _PROMPT_OVERHEAD_TOKENS
        for file in walk.files:
            if file.kind != "code":
                continue
            code_files += 1
            text = _read(file)
            lines += len(text.splitlines())
            info = extract(text, get_spec_for_path(str(file.path)))
            findings = run_rules(text, file.rel, info)
            rules += len(findings)
            selected = 0
            for unit in build_units(text, info, file.rel):
                units_total += 1
                if options.review_all or needs_review(unit, findings_in_unit(unit, findings), SymbolContext()):
                    selected += 1
                    size = sum(len(line) + 8 for _, line in unit.lines) // _CHARS_PER_TOKEN
                    input_tokens += int((system_tokens + size) * _VERIFY_FACTOR)
                    output_tokens += int(_OUTPUT_TOKENS_PER_UNIT * _VERIFY_FACTOR)
            reviewed += selected
            if selected or findings:
                input_tokens += _SUMMARY_TOKENS_PER_FILE * 4 // 5
                output_tokens += _SUMMARY_TOKENS_PER_FILE // 5
        if options.rules_only:
            input_tokens = output_tokens = reviewed = 0
        name = next((m for m in ALLOWED_LLM_MODELS if m.replace(".", "_").replace("-", "_") in model), None)
        cost = calculate_cost(name, input_tokens, output_tokens) if name else None
        return Estimate(source.label, len(walk.files), code_files, lines, units_total, reviewed, rules,
                        input_tokens + output_tokens, cost, walk.truncated, dict(walk.skipped))


async def _preflight(graph, model: str, rules_only: bool) -> None:
    """Fail before any work when Neo4j or the API key is unusable."""
    await asyncio.to_thread(graph.query, "RETURN 1")
    if not rules_only:
        llm, _, _ = get_llm(model)
        await llm.acomplete("Reply with OK.", "OK", label="preflight")


def _scanned_prefix(source: Source) -> str:
    """Where this scan's files are stored: the whole source, or the subfolder that was asked for."""
    return f"{source.prefix}/" + (f"{source.subpath.strip('/')}/" if source.subpath else "")


def _prune(graph, source: Source, keep: set) -> int:
    """Delete stored files that are no longer in the source."""
    prefix = _scanned_prefix(source)
    dao = graphDBdataAccess(graph)
    stale = [r["name"] for r in graph.query(LIST_DOCUMENTS, {"prefix": prefix}) if r["name"] not in keep]
    for name in stale:
        dao.delete_stale_document_content(name)
        graph.query(DELETE_DOCUMENT, {"name": name})
    return len(stale)


def _save_rules_only(graph, file: ScanFile, name: str, content_hash: str) -> None:
    """Stored under its own model name, so a later run with budget left reviews the file properly."""
    text = _read(file)
    findings = run_rules(text, name, extract(text, get_spec_for_path(str(file.path))))
    summary = FileSummary(risk_level(findings), f"Rule scan only: {len(findings)} findings in {name}. "
                                                "Not reviewed by the LLM.")
    save_analysis(graph, AnalysisReport(file=name, findings=findings, summary=summary),
                  RULES_ONLY_MODEL, content_hash)


def _check_files(graph, source: Source, options: ScanOptions, result: ScanResult) -> None:
    """Secrets in non-Python files and vulnerable dependencies. Free: no LLM. Earlier findings of a
    check are replaced only when it ran over everything, so a failed one loses nothing."""
    def walk(accept, max_bytes):
        return walk_files(source.scan_root, accept=accept, max_file_bytes=max_bytes, max_files=options.max_files)

    found: dict = {}
    replace = []

    secrets = walk(is_scannable, SCAN_MAX_FILE_BYTES)
    for file in secrets.files:
        for finding in scan_secrets(_read(file), file.path, _stored_name(source, file)):
            found.setdefault(finding.file, []).append(finding)
    if not secrets.truncated:
        replace.append(SECRET_RULE)

    # Versions are always recorded: it is local. Only the OSV lookup below is optional.
    manifests = walk(is_manifest, _MAX_MANIFEST_BYTES)
    packages, dependencies, parsed = [], [], []
    unpinned_total = 0
    complete = not manifests.truncated
    for file in manifests.files:
        name = _stored_name(source, file)
        try:
            text = _read(file)
            entries = read_packages(text, file.path, name)
            pinned, unpinned = parse_manifest(text, file.path, name)
        except Exception as e:
            result.errors.append(f"{file.rel}: cannot read dependencies: {e}")
            complete = False
            continue
        parsed.append(name)
        packages.extend(entries)
        dependencies.extend(pinned)
        unpinned_total += unpinned
    save_packages(graph, packages, parsed, _scanned_prefix(source) if complete else None)

    if options.check_dependencies:
        result.unpinned_dependencies = unpinned_total
        try:
            for finding in check_dependencies(dependencies) if dependencies else []:
                found.setdefault(finding.file, []).append(finding)
            result.dependencies = len({(d.name, d.version) for d in dependencies})
            if complete:
                replace.append(DEPENDENCY_RULE)
        except Exception as e:
            logger.debug("Dependency check failed", exc_info=True)
            result.errors.append(f"dependency check failed: {e}")

    for rule in replace:
        graph.query(DELETE_RULE_FINDINGS, {"rule": rule, "prefix": _scanned_prefix(source)})
    for name, findings in found.items():
        save_analysis(graph, AnalysisReport(file=name, findings=findings), RULES_ONLY_MODEL, "")


async def scan(
    target: str, model: str, credentials: Neo4jCredentials, options: Optional[ScanOptions] = None,
) -> ScanResult:
    """Scan a folder, zip or GitHub URL. A failing file is recorded and never stops the scan."""
    options = options or ScanOptions()
    graph = create_graph_database_connection(credentials)
    await _preflight(graph, model, options.rules_only)
    await asyncio.to_thread(graph.query, CREATE_ENTITY_INDEX)

    _report(options, "fetching")
    with open_source(target, options.ref, options.restrict_local) as source:
        walk = _walk(source, options)
        result = ScanResult(source.label, source.prefix, source.commit, files=len(walk.files),
                            truncated=walk.truncated, skipped=dict(walk.skipped))
        if not walk.files:
            result.status = "failed"
            result.errors.append("no files to scan")
            return result

        names = {file.path: _stored_name(source, file) for file in walk.files}
        if not walk.truncated:
            result.removed = await asyncio.to_thread(_prune, graph, source, set(names.values()))

        stored = []
        for number, file in enumerate(walk.files, 1):
            progress.info(f"ingest [{number}/{len(walk.files)}] {file.rel}")
            _report(options, "ingest", number, len(walk.files))
            try:
                out = await ingest(
                    str(file.path), model, credentials, root_dir=str(source.root), name_prefix=source.prefix,
                    analyze=False, defer_finalize=True,
                    summarize_code=options.summarize and not options.rules_only,
                )
            except Exception as e:
                logger.debug("Ingest failed for %s", file.rel, exc_info=True)
                result.failed += 1
                result.errors.append(f"{file.rel}: {e}")
                continue
            stored.append(file)
            if out.get("status") == "skipped":
                result.unchanged += 1
            else:
                result.ingested += 1
            _add_usage(result, out.get("llmMetrics"))

        if not stored:
            result.status = "failed"
            return result

        progress.info("linking and indexing")
        _report(options, "indexing")
        await asyncio.to_thread(graph.query, SET_SCOPE, {"prefix": f"{source.prefix}/", "scope": source.prefix})
        try:
            await finalize_graph(credentials, model, rebuild_communities=options.communities, graph=graph)
        except Exception as e:
            logger.debug("Finalize failed", exc_info=True)
            result.errors.append(f"linking or indexing failed: {e}")

        await _analyze(graph, credentials, model, options, names, stored, result)

        progress.info("checking secrets and dependencies")
        _report(options, "dependencies")
        try:
            await asyncio.to_thread(_check_files, graph, source, options, result)
        except Exception as e:
            logger.debug("Secret and dependency check failed", exc_info=True)
            result.errors.append(f"secret and dependency check failed: {e}")

        result.findings = await asyncio.to_thread(graph.query, OPEN_FINDINGS, {"prefix": f"{source.prefix}/"})

    if result.errors or result.truncated or result.budget_exhausted:
        result.status = "partial"
    return result


async def _analyze(graph, credentials, model, options, names, stored, result: ScanResult) -> None:
    code = _risk_order([f for f in stored if f.kind == "code"])
    rows = await asyncio.to_thread(graph.query, ANALYZED_STATE, {"prefix": f"{result.prefix}/"})
    state = {r["file"]: (r["hash"], r["model"]) for r in rows}
    wanted = RULES_ONLY_MODEL if options.rules_only else model

    for number, file in enumerate(code, 1):
        name = names[file.path]
        _report(options, "review", number, len(code))
        content_hash = _hash_file(file.path)
        old_hash, old_model = state.get(name, (None, None))
        if old_hash == content_hash and (old_model == wanted or options.rules_only):
            result.already_reviewed += 1
            continue
        over_budget = not options.rules_only and result.tokens >= options.token_budget
        if options.rules_only or over_budget:
            result.budget_exhausted = result.budget_exhausted or over_budget
            # An unchanged file keeps what an earlier model already found.
            if old_hash != content_hash:
                try:
                    await asyncio.to_thread(_save_rules_only, graph, file, name, content_hash)
                except Exception as e:
                    result.errors.append(f"{file.rel}: rule scan failed: {e}")
                    continue
            result.rules_only += 1
            continue

        progress.info(f"review [{number}/{len(code)}] {file.rel}  ({result.tokens:,} of "
                      f"{options.token_budget:,} tokens used)")
        analysis = await _analyze_if_stale(
            str(file.path), name, get_spec_for_path(str(file.path)), content_hash, model, options.review_all,
            credentials, DEFAULT_EMBEDDING_PROVIDER, DEFAULT_EMBEDDING_MODEL,
        )
        _add_usage(result, analysis.get("reviewMetrics"))
        if analysis.get("status") == "failed":
            result.errors.append(f"{file.rel}: analysis failed: {analysis.get('error')}")
            continue
        result.reviewed += 1
        result.errors.extend(f"{file.rel}: {e}" for e in analysis.get("errors", []))


def _report(options: "ScanOptions", stage: str, done: int = 0, total: int = 0) -> None:
    if options.on_progress:
        options.on_progress(stage, done, total)


def _add_usage(result: ScanResult, metrics: Optional[dict]) -> None:
    if not metrics:
        return
    result.tokens += metrics.get("total_tokens", 0)
    result.cost_usd += metrics.get("cost_usd") or 0.0
