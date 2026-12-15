"""Plain-text output for the terminal: one status line per file, then the findings."""
from ..code_analysis.models import SEVERITY_ORDER

_INDENT = " " * 10


def file_status(result: dict) -> str:
    """Short status of one ingest() result."""
    analysis = result.get("analysis") or {}
    if analysis.get("status") == "failed":
        return f"analysis failed: {analysis.get('error', 'unknown error')}"
    if "findings" in analysis:
        count = analysis["findings"]
        text = f"{count} finding{'' if count == 1 else 's'}"
        if analysis.get("status") == "partial":
            text += " (partial: some code was not reviewed)"
        return text
    if result.get("status") == "skipped":
        return "skipped, unchanged"
    return "ingested"


def format_findings(findings: list) -> str:
    """findings: dicts with severity, file, start_line, title, fix. Most severe first."""
    if not findings:
        return "No new findings."
    ordered = sorted(findings, key=lambda f: (SEVERITY_ORDER.index(f["severity"]), f["file"], f["start_line"]))
    counts = ", ".join(
        f"{n} {severity}" for severity in SEVERITY_ORDER
        if (n := sum(f["severity"] == severity for f in ordered))
    )
    lines = [f"FINDINGS ({len(ordered)}: {counts})"]
    for f in ordered:
        lines.append("")
        lines.append(f"{f['severity'].upper():<9} {f['file']}:{f['start_line']}  {f['title']}")
        lines.append(f"{_INDENT}fix: {f['fix']}")
    return "\n".join(lines)


def format_estimate(estimate, budget: int) -> str:
    cost = "unknown" if estimate.cost_usd is None else f"${estimate.cost_usd:.2f}"
    lines = [
        f"DRY RUN: {estimate.source}",
        f"files: {estimate.files} ({estimate.code_files} code, {estimate.lines:,} lines)",
        f"review units: {estimate.reviewed_units} of {estimate.units} would go to the LLM",
        f"rule findings (free): {estimate.rule_findings}",
        f"estimated tokens: {estimate.tokens:,} (about {cost}), rough",
        f"budget: {budget:,} tokens, " + ("enough" if estimate.tokens <= budget else
                                          "NOT enough: the riskiest files are reviewed first"),
    ]
    if estimate.truncated:
        lines.append("file cap reached: some files are left out")
    return "\n".join(lines)


def format_scan(result) -> str:
    """A ScanResult: what was covered, what it cost, then the findings."""
    lines = [
        f"SCAN {result.status.upper()}: {result.source}" + (f" @ {result.commit[:7]}" if result.commit else ""),
        f"stored as: {result.prefix}/",
        f"files: {result.files} found, {result.ingested} ingested, {result.unchanged} unchanged, "
        f"{result.failed} failed, {result.removed} removed",
        f"review: {result.reviewed} reviewed, {result.already_reviewed} already reviewed, "
        f"{result.rules_only} rule scan only",
        f"tokens: {result.tokens:,} (about ${result.cost_usd:.4f})",
    ]
    if result.dependencies or result.unpinned_dependencies:
        lines.append(f"dependencies: {result.dependencies} checked, "
                     f"{result.unpinned_dependencies} without an exact version")
    if result.budget_exhausted:
        lines.append("token budget reached: run again to review the remaining files")
    if result.truncated:
        lines.append("file cap reached: some files were not scanned")
    if result.errors:
        lines.append(f"errors ({len(result.errors)}):")
        lines += [f"  {e}" for e in result.errors[:10]]
        if len(result.errors) > 10:
            lines.append("  ... see the log file")
    lines.append("")
    lines.append(format_findings(result.findings) if result.findings else "No open findings.")
    return "\n".join(lines)


def format_answer(result: dict) -> str:
    """A retrieve() result: the answer, then where it came from."""
    lines = [result["answer"].strip()]
    if result.get("sources"):
        lines.append("")
        lines.append("Sources: " + ", ".join(result["sources"]))
    return "\n".join(lines)
