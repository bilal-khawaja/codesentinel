"""Tests of the scan orchestrator. Offline: ingest, review and the graph are fakes."""
import asyncio

import pytest

from pipeline.code_parsing.resolver import resolve_links
from pipeline.ingestion import scan as scan_module
from pipeline.ingestion.ingest import _reviewed_hash
from pipeline.shared.report import format_estimate, format_scan


class FakeGraph:
    def __init__(self):
        self.documents, self.state, self.findings, self.deleted = [], [], [], []

    def query(self, query, params=None):
        if query == scan_module.LIST_DOCUMENTS:
            return [{"name": n} for n in self.documents if n.startswith(params["prefix"])]
        if query == scan_module.DELETE_DOCUMENT:
            self.deleted.append(params["name"])
        if query == scan_module.ANALYZED_STATE:
            return self.state
        if query == scan_module.OPEN_FINDINGS:
            return self.findings
        return []


class FakeAccess:
    def __init__(self, graph):
        pass

    def delete_stale_document_content(self, name):
        pass


@pytest.fixture
def env(monkeypatch, tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    (project / "safe.py").write_text("def f():\n    return 1\n")
    (project / "risky.py").write_text("import os\n\ndef run(cmd):\n    os.system(cmd)\n")
    (project / "notes.md").write_text("# notes\n")

    graph = FakeGraph()
    calls = {"ingest": [], "review": [], "rules_only": [], "finalize": 0}

    async def fake_ingest(path, model, credentials, **kwargs):
        calls["ingest"].append((path, kwargs))
        return {"status": "ok"}

    async def fake_review(path, name, *args):
        calls["review"].append(name)
        return {"status": "ok", "errors": [], "reviewMetrics": {"total_tokens": 100, "cost_usd": 0.001}}

    async def fake_finalize(*args, **kwargs):
        calls["finalize"] += 1

    async def fake_preflight(*args):
        pass

    monkeypatch.setattr(scan_module, "create_graph_database_connection", lambda creds: graph)
    monkeypatch.setattr(scan_module, "graphDBdataAccess", FakeAccess)
    monkeypatch.setattr(scan_module, "ingest", fake_ingest)
    monkeypatch.setattr(scan_module, "_analyze_if_stale", fake_review)
    monkeypatch.setattr(scan_module, "finalize_graph", fake_finalize)
    monkeypatch.setattr(scan_module, "_preflight", fake_preflight)
    monkeypatch.setattr(scan_module, "save_analysis",
                        lambda g, report, model, content_hash: calls["rules_only"].append((report.file, model)))
    return graph, calls, project


def run(project, **options):
    return asyncio.run(scan_module.scan(str(project), "m", object(), scan_module.ScanOptions(**options)))


def test_ingests_code_only_deferred_and_finalizes_once(env):
    _, calls, project = env
    result = run(project)
    assert result.status == "ok" and result.files == 2 and result.ingested == 2
    assert calls["finalize"] == 1
    for _, kwargs in calls["ingest"]:
        assert kwargs["defer_finalize"] and not kwargs["analyze"]
        assert kwargs["name_prefix"] == result.prefix


def test_riskiest_file_is_reviewed_first_and_tokens_are_counted(env):
    _, calls, project = env
    result = run(project)
    assert calls["review"] == [f"{result.prefix}/risky.py", f"{result.prefix}/safe.py"]
    assert result.tokens == 200 and result.reviewed == 2


def test_budget_stops_llm_review_and_keeps_rule_scan(env):
    _, calls, project = env
    result = run(project, token_budget=50)
    assert [n.split("/")[-1] for n in calls["review"]] == ["risky.py"]
    assert calls["rules_only"] == [(f"{result.prefix}/safe.py", "rules-only")]
    assert result.budget_exhausted and result.status == "partial"


def test_rules_only_never_calls_the_llm(env):
    _, calls, project = env
    result = run(project, rules_only=True)
    assert calls["review"] == [] and len(calls["rules_only"]) == 2
    assert result.tokens == 0 and result.status == "ok"


def test_unchanged_reviewed_file_is_not_reviewed_again(env):
    graph, calls, project = env
    prefix = scan_module._local_prefix(project.resolve())
    graph.state = [{"file": f"{prefix}/safe.py", "hash": scan_module._hash_file(project / "safe.py"), "model": "m"}]
    result = run(project)
    assert [n.split("/")[-1] for n in calls["review"]] == ["risky.py"]
    assert result.already_reviewed == 1


def test_one_failing_file_does_not_stop_the_scan(env, monkeypatch):
    _, _, project = env

    async def flaky(path, *args, **kwargs):
        if path.endswith("safe.py"):
            raise ValueError("boom")
        return {"status": "ok"}

    monkeypatch.setattr(scan_module, "ingest", flaky)
    result = run(project)
    assert result.failed == 1 and result.ingested == 1 and result.status == "partial"
    assert "safe.py" in result.errors[0]


def test_removed_files_are_pruned_only_under_this_source(env):
    graph, _, project = env
    prefix = scan_module._local_prefix(project.resolve())
    graph.documents = [f"{prefix}/gone.py", f"{prefix}/safe.py", "other/repo/gone.py"]
    assert run(project).removed == 1
    assert graph.deleted == [f"{prefix}/gone.py"]


def test_truncated_walk_never_prunes(env):
    graph, _, project = env
    graph.documents = [f"{scan_module._local_prefix(project.resolve())}/gone.py"]
    result = run(project, max_files=1)
    assert result.truncated and graph.deleted == []


def test_estimate_needs_no_graph_or_llm(env):
    _, _, project = env
    everything = scan_module.estimate(str(project), options=scan_module.ScanOptions(review_all=True))
    triaged = scan_module.estimate(str(project))
    assert 0 < triaged.tokens < everything.tokens and triaged.cost_usd > 0
    assert "DRY RUN" in format_estimate(triaged, 500_000)


def test_scan_report_lists_findings(env):
    graph, _, project = env
    graph.findings = [{"id": "F-1", "severity": "high", "file": "local/x/risky.py", "start_line": 4,
                       "title": "Command injection", "fix": "use subprocess"}]
    result = run(project)
    assert result.by_severity == {"high": 1}
    assert "Command injection" in format_scan(result)


def test_failed_review_is_retried_next_run():
    class Report:
        errors = ["f: 429"]

    assert _reviewed_hash(Report(), "h") == ""
    Report.errors = ["syntax error: skipped LLM review"]
    assert _reviewed_hash(Report(), "h") == "h"


def _entity(kind, file, name=None, scope=None, **extra):
    return {"id": f"{file}::{name}" if name else file, "type": kind, "file": file, "qualname": name,
            "name": name, "parent": None, "scope": scope, **extra}


def test_links_never_cross_scanned_sources():
    entities = [
        _entity("Module", "o/a/main.py", scope="o/a", imports=["helper|utils|helper"]),
        _entity("Function", "o/a/main.py", "run", "o/a", calls=["helper"]),
        _entity("Module", "o/a/utils.py", scope="o/a", imports=[]),
        _entity("Function", "o/a/utils.py", "helper", "o/a"),
        _entity("Module", "o/b/utils.py", scope="o/b", imports=[]),
        _entity("Function", "o/b/utils.py", "helper", "o/b"),
    ]
    edges = resolve_links(entities)
    assert ("o/a/main.py::run", "CALLS", "o/a/utils.py::helper") in edges
    assert not any("o/b" in target for _, _, target in edges)
    only_in_b = [e for e in entities if e["file"] != "o/a/utils.py"]
    assert resolve_links(only_in_b) == set()
