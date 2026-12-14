"""Tests of ingest(name_prefix=, defer_finalize=) and finalize_graph. Offline: every graph and embedding step is a recorder."""
import asyncio

import pytest

from pipeline.ingestion import ingest as ingest_module

WHOLE_GRAPH_STEPS = ["link", "chunk_index", "fulltext_index", "entity_embedding", "communities"]


class FakeAccess:
    def __init__(self, graph):
        self.names = graph.names
        self.hashes = graph.hashes

    def get_document_content_hash(self, name):
        return self.hashes.get(name)

    def delete_stale_document_content(self, name):
        pass

    def create_source_node(self, node):
        self.names.append(node.file_name)

    def set_document_content_hash(self, name, h):
        self.hashes[name] = h
        self.names.append(("hash", name))


class FakeGraph:
    def __init__(self):
        self.names, self.hashes, self.calls = [], {}, []


@pytest.fixture
def env(monkeypatch, tmp_path):
    graph = FakeGraph()
    calls = graph.calls
    analysis = []

    async def fake_analysis(*args):
        analysis.append(args[2])
        return {"status": "ok"}

    def rec(name):
        return lambda *a, **k: calls.append(name)

    monkeypatch.setattr(ingest_module, "create_graph_database_connection", lambda creds: graph)
    monkeypatch.setattr(ingest_module, "graphDBdataAccess", FakeAccess)
    monkeypatch.setattr(ingest_module, "create_relation_between_chunks",
                        lambda g, name, chunks: [{"chunk_id": f"{name}#{i}", "chunk_doc": c} for i, c in enumerate(chunks)])
    monkeypatch.setattr(ingest_module, "create_chunk_embeddings", lambda *a: None)
    monkeypatch.setattr(ingest_module, "save_graphDocuments_in_neo4j", lambda *a: None)
    monkeypatch.setattr(ingest_module, "handle_backticks_nodes_relationship_id_type", lambda gd: gd)
    monkeypatch.setattr(ingest_module, "get_chunk_and_graphDocument", lambda *a: [])
    monkeypatch.setattr(ingest_module, "merge_relationship_between_chunk_and_entites", lambda *a: None)
    monkeypatch.setattr(ingest_module, "link_code_references", rec("link"))
    monkeypatch.setattr(ingest_module, "create_chunk_vector_index", rec("chunk_index"))
    monkeypatch.setattr(ingest_module, "create_vector_fulltext_indexes", rec("fulltext_index"))
    monkeypatch.setattr(ingest_module, "create_entity_embedding", rec("entity_embedding"))
    monkeypatch.setattr(ingest_module, "create_communities", rec("communities"))
    monkeypatch.setattr(ingest_module, "_run_analysis", fake_analysis)

    class Creds:
        uri = userName = password = database = "x"

    source = tmp_path / "pkg" / "a.py"
    source.parent.mkdir()
    source.write_text("def f():\n    return 1\n")
    return graph, analysis, source, tmp_path, Creds()


def run_ingest(env, **kwargs):
    graph, _, source, root, creds = env
    return asyncio.run(ingest_module.ingest(
        str(source), "openai_gpt_4_1_mini", creds, root_dir=str(root), summarize_code=False, **kwargs,
    ))


def test_name_prefix_namespaces_the_stored_name(env):
    result = run_ingest(env, name_prefix="owner/repo/")
    assert result["fileName"] == "owner/repo/pkg/a.py"
    assert env[0].hashes == {"owner/repo/pkg/a.py": env[0].hashes["owner/repo/pkg/a.py"]}


def test_no_prefix_keeps_the_plain_name(env):
    assert run_ingest(env)["fileName"] == "pkg/a.py"


def test_defer_skips_every_whole_graph_step_and_analysis(env):
    graph, analysis, *_ = env
    run_ingest(env, defer_finalize=True, analyze=True)
    assert graph.calls == [] and analysis == []
    assert graph.hashes


def test_deferred_then_finalize_equals_one_shot(env):
    graph, analysis, _, _, creds = env
    run_ingest(env, rebuild_communities=True)
    one_shot = sorted(graph.calls)
    graph.calls.clear()
    graph.hashes.clear()
    run_ingest(env, defer_finalize=True, rebuild_communities=True)
    asyncio.run(ingest_module.finalize_graph(creds, "openai_gpt_4_1_mini"))
    assert sorted(graph.calls) == one_shot == sorted(WHOLE_GRAPH_STEPS)


def test_finalize_without_communities_skips_them(env):
    graph, _, _, _, creds = env
    asyncio.run(ingest_module.finalize_graph(creds, "openai_gpt_4_1_mini", rebuild_communities=False))
    assert "communities" not in graph.calls and "link" in graph.calls


def test_two_files_defer_finalize_runs_once(env):
    graph, _, source, root, creds = env
    second = root / "pkg" / "b.py"
    second.write_text("def g():\n    return 2\n")
    run_ingest(env, defer_finalize=True)
    asyncio.run(ingest_module.ingest(str(second), "m", creds, root_dir=str(root), summarize_code=False,
                                     defer_finalize=True))
    asyncio.run(ingest_module.finalize_graph(creds, "m"))
    assert sorted(graph.calls) == sorted(WHOLE_GRAPH_STEPS)


def test_non_deferred_analysis_still_runs(env):
    _, analysis, *_ = env
    run_ingest(env, analyze=True)
    assert analysis == ["pkg/a.py"] or len(analysis) == 1
