import hashlib
from pathlib import Path
import logging
import asyncio
from ..shared.constants import DEFAULT_EMBEDDING_PROVIDER, DEFAULT_EMBEDDING_MODEL
from ..graphdb.db import (
    Neo4jCredentials,
    create_graph_database_connection,
    save_graphDocuments_in_neo4j,
    handle_backticks_nodes_relationship_id_type,
    get_chunk_and_graphDocument,
)
from ..document_sources.local_file import get_documents_from_file_by_path
from ..document_sources.web_pages import get_documents_from_web_page
from ..document_sources.wikipedia import get_documents_from_wikipedia
from ..chunking.create_chunks import CreateChunksofDocument
from ..relationships.make_relationships import (
    create_relation_between_chunks,
    create_chunk_embeddings,
    create_chunk_vector_index,
    merge_relationship_between_chunk_and_entites,
)
from ..llm_setup.llm import get_graph_from_llm, get_llm
from ..graphdb.graphDB_dataAccess import graphDBdataAccess, sourceNode
from ..indexing_embedding.post_processing import create_vector_fulltext_indexes, create_entity_embedding
from ..communities.make_communities import create_communities
from ..code_parsing.language_spec import get_spec_for_path
from ..code_parsing.extractor import extract
from ..code_parsing.chunker import chunk_code
from ..code_parsing.graph_builder import build_graph_documents
from ..code_parsing.linker import link_code_references
from ..code_parsing.summarizer import build_summary_inputs, summarize_symbols
from ..code_analysis.analyzer import analyze_file
from ..code_analysis.context import ReviewUnit, SymbolContext, build_units, fetch_symbol_context
from ..code_analysis.store import save_analysis

logger = logging.getLogger(__name__)


def _hash_pages(pages) -> str:
    return hashlib.sha1("".join(p.page_content for p in pages).encode("utf-8")).hexdigest()


def _hash_file(source_path) -> str:
    with open(source_path, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()


async def _resolve_existing_document_async(file_name: str, content_hash: str, credentials: Neo4jCredentials) -> str:
    """Non-blocking check for existing document status."""
    def _check():
        graph = create_graph_database_connection(credentials)
        dao = graphDBdataAccess(graph)
        existing_hash = dao.get_document_content_hash(file_name)
        if existing_hash is None:
            return "new"
        if existing_hash == content_hash:
            return "unchanged"
        logger.info(f"'{file_name}' content changed — deleting stale content before re-ingest.")
        dao.delete_stale_document_content(file_name)
        return "changed"

    return await asyncio.to_thread(_check)

def _skipped_result(file_name) -> dict:
    logger.info(f"Skipping ingest: '{file_name}' content is unchanged since last ingest.")
    return {"fileName": file_name, "status": "skipped", "reason": "unchanged_content"}


async def ingest(
    source_path: str,
    model: str,
    credentials: Neo4jCredentials,
    allowed_nodes: str = None,
    allowed_relationships: str = None,
    chunks_to_combine: int = 5,
    token_chunk_size: int = 500,
    chunk_overlap: int = 20,
    embedding_provider: str = DEFAULT_EMBEDDING_PROVIDER,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    rebuild_communities: bool = True,
    summarize_code: bool = True,
    root_dir: str = None,
    analyze: bool = True,
    review_model: str = None,
    review_all: bool = True,
    name_prefix: str = None,
    defer_finalize: bool = False,
) -> dict:
    """Load a local file, extract a graph via LLM, and write it into Neo4j.
    Source code files (see code_parsing/language_spec.py) skip the LLM extraction and are
    parsed with tree-sitter instead; summarize_code adds a one-line LLM summary to symbols
    that have no docstring. root_dir makes the stored file name root-relative ("pkg/a.py"),
    which cross-file linking of calls and imports needs. If this exact content was already ingested, this is a no-op.
    analyze=True (code only) then scans the file for vulnerabilities and bugs after linking and stores the findings;
    review_model picks the reviewing LLM (default: model), review_all=False limits LLM review to risky units.
    A code file that was ingested but never analyzed is analyzed even though ingest itself is skipped.
    An analysis failure is reported in the result's "analysis" block and never fails the ingest.
    If the file exists but its content changed, the old chunks/entities are replaced.
    name_prefix ("owner/repo") is put in front of the stored file name so same-named files of different repos
    do not collide. defer_finalize=True stores only this file (parse, chunk, embed, write, content hash) and skips
    the whole-graph steps: call linking, indexes, entity embeddings, communities, and the analysis (it needs the
    links). The caller then runs finalize_graph() once after the last file and analyzes afterwards."""
    file_name = source_path.split("/")[-1].split("\\")[-1]
    if root_dir:
        file_name = Path(source_path).resolve().relative_to(Path(root_dir).resolve()).as_posix()
    if name_prefix:
        file_name = f"{name_prefix.strip('/')}/{file_name}"
    content_hash = _hash_file(source_path)

    spec = get_spec_for_path(source_path)
    if spec:
        return await _ingest_code(
            source_path, file_name, spec, content_hash, model, credentials,
            embedding_provider, embedding_model, rebuild_communities, summarize_code,
            analyze and not defer_finalize, review_model or model, review_all, defer_finalize,
        )

    file_name, pages, _ = await asyncio.to_thread(get_documents_from_file_by_path, source_path, file_name)
    if not pages:
        raise ValueError(f"No content extracted from {source_path}")

    status = await _resolve_existing_document_async(file_name, content_hash, credentials)
    if status == "unchanged":
        return _skipped_result(file_name)

    return await _ingest_pages(
        file_name, pages, content_hash, model, credentials, allowed_nodes, allowed_relationships,
        chunks_to_combine, token_chunk_size, chunk_overlap, embedding_provider, embedding_model,
        rebuild_communities, defer_finalize,
    )


async def _ingest_pages(
    file_name,
    pages,
    content_hash,
    model,
    credentials,
    allowed_nodes,
    allowed_relationships,
    chunks_to_combine,
    token_chunk_size,
    chunk_overlap,
    embedding_provider,
    embedding_model,
    rebuild_communities: bool = True,
    defer_finalize: bool = False,
) -> dict:
    graph = create_graph_database_connection(credentials)
    graphDb_data_Access = graphDBdataAccess(graph)
    obj_source_node = sourceNode()
    obj_source_node.file_name = file_name
    obj_source_node.model = model
    await asyncio.to_thread(graphDb_data_Access.create_source_node, obj_source_node)

    for page in pages:
        page.page_content = page.page_content.replace('"', '').replace("'", '').replace('\n', ' ')

    chunks = CreateChunksofDocument(pages).split_file_into_chunks(
        token_chunk_size, chunk_overlap, embedding_model=embedding_model
    )
    chunkId_chunkDoc_list = await asyncio.to_thread(
        create_relation_between_chunks, graph, file_name, chunks
    )

    chunk_emb_task = asyncio.to_thread(
        create_chunk_embeddings, graph, chunkId_chunkDoc_list, file_name, embedding_provider, embedding_model
    )
    llm_extract_task = get_graph_from_llm(
        model, chunkId_chunkDoc_list, allowed_nodes, allowed_relationships, chunks_to_combine
    )

    _, (graph_documents, token_usage) = await asyncio.gather(chunk_emb_task, llm_extract_task)

    return await _finalize(
        graph, graphDb_data_Access, credentials, file_name, content_hash, graph_documents,
        chunkId_chunkDoc_list, model, embedding_provider, embedding_model, rebuild_communities, token_usage,
        defer_finalize=defer_finalize,
    )


async def _ingest_code(
    source_path,
    file_name,
    spec,
    content_hash,
    model,
    credentials,
    embedding_provider,
    embedding_model,
    rebuild_communities,
    summarize_code,
    analyze=False,
    review_model=None,
    review_all=True,
    defer_finalize=False,
) -> dict:
    """Source code path: tree-sitter chunks and graph instead of text cleaning,
    token chunking and LLM entity extraction. Whitespace is kept as is."""
    status = await _resolve_existing_document_async(file_name, content_hash, credentials)
    if status == "unchanged":
        result = _skipped_result(file_name)
        if analyze:
            result["analysis"] = await _analyze_if_stale(
                source_path, file_name, spec, content_hash, review_model, review_all,
                credentials, embedding_provider, embedding_model,
            )
        return result

    with open(source_path, encoding="utf-8", errors="replace") as f:
        source = f.read()
    info = extract(source, spec)
    chunks = chunk_code(source, info, file_name)
    if not chunks:
        raise ValueError(f"No content extracted from {source_path}")

    graph = create_graph_database_connection(credentials)
    graphDb_data_Access = graphDBdataAccess(graph)
    obj_source_node = sourceNode()
    obj_source_node.file_name = file_name
    obj_source_node.model = model
    await asyncio.to_thread(graphDb_data_Access.create_source_node, obj_source_node)

    chunkId_chunkDoc_list = await asyncio.to_thread(create_relation_between_chunks, graph, file_name, chunks)

    summary_inputs = build_summary_inputs(info) if summarize_code else {}
    llm, _, usage_handler = get_llm(model) if summary_inputs else (None, None, None)
    chunk_emb_task = asyncio.to_thread(
        create_chunk_embeddings, graph, chunkId_chunkDoc_list, file_name, embedding_provider, embedding_model
    )
    summary_task = summarize_symbols(llm, summary_inputs) if summary_inputs else asyncio.sleep(0, result={})
    _, summaries = await asyncio.gather(chunk_emb_task, summary_task)

    graph_documents = build_graph_documents(info, chunkId_chunkDoc_list, file_name, summaries)
    token_usage = usage_handler.report().get("total_tokens", 0) if usage_handler else 0
    result = await _finalize(
        graph, graphDb_data_Access, credentials, file_name, content_hash, graph_documents,
        chunkId_chunkDoc_list, model, embedding_provider, embedding_model, rebuild_communities, token_usage,
        link_code=True, defer_finalize=defer_finalize,
    )
    result["llmMetrics"] = llm.metrics.summary() if llm else None
    if analyze:
        result["analysis"] = await _run_analysis(
            graph, source, file_name, info, content_hash, review_model, review_all,
            embedding_provider, embedding_model,
        )
    return result


async def _analyze_if_stale(
    source_path, file_name, spec, content_hash, review_model, review_all,
    credentials, embedding_provider, embedding_model,
) -> dict:
    """Unchanged file: analyze it only if it was never analyzed, or was analyzed at other content or by another
    review model (findings from an old model must not outlive a switch to a new one)."""
    try:
        graph = create_graph_database_connection(credentials)
        rows = await asyncio.to_thread(
            graph.query,
            "MATCH (m:__Entity__ {id: $id, type: 'Module'}) RETURN m.analyzed_hash AS h, m.analysis_model AS model",
            {"id": file_name},
        )
        if not rows:
            return {"status": "skipped", "reason": "no_module_node"}
        if rows[0]["h"] == content_hash and rows[0]["model"] == review_model:
            return {"status": "skipped", "reason": "already_analyzed"}
        with open(source_path, encoding="utf-8", errors="replace") as f:
            source = f.read()
        info = extract(source, spec)
    except Exception as e:
        logger.error(f"Analysis setup failed for {file_name}: {e}")
        return {"status": "failed", "error": str(e)}
    return await _run_analysis(
        graph, source, file_name, info, content_hash, review_model, review_all, embedding_provider, embedding_model,
    )


async def _run_analysis(
    graph, source, file_name, info, content_hash, review_model, review_all, embedding_provider, embedding_model,
) -> dict:
    """Rule scan + LLM review + store. Never raises: a failure comes back as status "failed"."""
    try:
        review_llm, _, _ = get_llm(review_model)
        units = build_units(source, info, file_name)
        contexts = await asyncio.to_thread(_fetch_contexts, graph, units)
        report = await analyze_file(
            review_llm, source, file_name, info,
            get_context=lambda unit: contexts.get(_unit_key(unit), SymbolContext()),
            review_all=review_all,
        )
        saved = await asyncio.to_thread(
            save_analysis, graph, report, review_model, _reviewed_hash(report, content_hash),
            embedding_provider, embedding_model,
        )
    except Exception as e:
        logger.error(f"Analysis failed for {file_name}: {e}")
        return {"status": "failed", "error": str(e)}
    return {
        "status": "ok" if not report.errors else "partial",
        "findings": saved["saved"],
        "dismissed": saved["dismissed"],
        "riskLevel": report.summary.risk_level if report.summary else "none",
        "reviewedUnits": len(report.reviewed),
        "droppedFindings": len(report.dropped),
        "items": [
            f.model_dump(include={"id", "severity", "file", "start_line", "title", "fix"}) for f in report.findings
        ],
        "errors": report.errors,
        "reviewModel": review_model,
        "reviewMetrics": report.llm_metrics,
    }


def _reviewed_hash(report, content_hash: str) -> str:
    """Empty when an LLM call failed, so the next run reviews the file again. A syntax error is final."""
    failed = [e for e in report.errors if not e.startswith("syntax error")]
    return "" if failed else content_hash


def _unit_key(unit: ReviewUnit):
    return (unit.file, unit.symbol)


def _fetch_contexts(graph, units) -> dict:
    contexts = {}
    for unit in units:
        if unit.symbol is None:
            continue
        try:
            contexts[_unit_key(unit)] = fetch_symbol_context(graph, f"{unit.file}::{unit.symbol}", unit.decorated)
        except Exception as e:
            logger.warning(f"No graph context for {unit.file}::{unit.symbol}: {e}")
    return contexts


async def finalize_graph(
    credentials: Neo4jCredentials,
    model: str,
    embedding_provider: str = DEFAULT_EMBEDDING_PROVIDER,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    rebuild_communities: bool = True,
    link_code: bool = True,
    graph=None,
) -> None:
    """The whole-graph steps of an ingest: link code references, vector/fulltext indexes, entity embeddings and
    (optionally) communities. ingest() runs it after every file; with defer_finalize=True the caller runs it once
    after the last file. Idempotent, so a repeat call only redoes the work."""
    graph = graph or create_graph_database_connection(credentials)
    if link_code:
        await asyncio.to_thread(link_code_references, graph)

    post_processing_tasks = [
        asyncio.to_thread(create_chunk_vector_index, graph, embedding_provider, embedding_model),
        asyncio.to_thread(create_vector_fulltext_indexes, credentials, embedding_provider, embedding_model),
        asyncio.to_thread(create_entity_embedding, graph, embedding_provider, embedding_model),
    ]
    await asyncio.gather(*post_processing_tasks)

    if rebuild_communities:
        await asyncio.to_thread(
            create_communities,
            credentials.uri, credentials.userName, credentials.password, credentials.database,
            model=model, embedding_provider=embedding_provider, embedding_model=embedding_model,
        )


async def _finalize(
    graph,
    graphDb_data_Access,
    credentials,
    file_name,
    content_hash,
    graph_documents,
    chunkId_chunkDoc_list,
    model,
    embedding_provider,
    embedding_model,
    rebuild_communities,
    token_usage,
    link_code=False,
    defer_finalize=False,
) -> dict:
    """Shared tail of every ingest path: write the graph, link chunks to entities, then (unless deferred) run
    finalize_graph, and store the content hash last so a failed finalize makes the next run retry the file.
    Deferred: the hash is stored right after the write; the caller owes one finalize_graph() call."""
    graph_documents = handle_backticks_nodes_relationship_id_type(graph_documents)
    await asyncio.to_thread(save_graphDocuments_in_neo4j, graph, graph_documents)

    chunks_and_graphDocuments_list = get_chunk_and_graphDocument(graph_documents, chunkId_chunkDoc_list)
    await asyncio.to_thread(merge_relationship_between_chunk_and_entites, graph, chunks_and_graphDocuments_list)

    if not defer_finalize:
        await finalize_graph(
            credentials, model, embedding_provider, embedding_model, rebuild_communities, link_code, graph,
        )

    await asyncio.to_thread(graphDb_data_Access.set_document_content_hash, file_name, content_hash)

    logger.info(f"Ingest complete for {file_name}, token usage: {token_usage}")
    return {
        "fileName": file_name,
        "totalChunks": len(chunkId_chunkDoc_list),
        "nodeCount": sum(len(gd.nodes) for gd in graph_documents),
        "relationshipCount": sum(len(gd.relationships) for gd in graph_documents),
        "tokenUsage": token_usage,
    }


def _url_document_name(url: str) -> str:
    """The whole URL (without #fragment) names the document: the last path segment alone
    collides across sites, and one page's re-ingest would delete the other's chunks."""
    name = url.split("#")[0].strip()
    if len(name) > 255:
        name = f"{name[:214]}~{hashlib.sha1(name.encode('utf-8')).hexdigest()}"
    return name


async def ingest_from_url(
    source_url: str,
    model: str,
    credentials: Neo4jCredentials,
    allowed_nodes: str = None,
    allowed_relationships: str = None,
    chunks_to_combine: int = 5,
    token_chunk_size: int = 500,
    chunk_overlap: int = 20,
    embedding_provider: str = DEFAULT_EMBEDDING_PROVIDER,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    rebuild_communities: bool = True,
) -> dict:
    """Load a URL, extract a graph via LLM, and write it into Neo4j.
    If this exact content was already ingested, this is a no-op. If the content
    changed, the old chunks/entities are replaced."""
    
    file_name = _url_document_name(source_url)

    pages = await asyncio.to_thread(get_documents_from_web_page, source_url)
    
    if not pages:
        raise ValueError(f"No content extracted from {source_url}")
    
    content_hash = _hash_pages(pages)
    
    status = await _resolve_existing_document_async(file_name, content_hash, credentials)
    if status == "unchanged":
        return _skipped_result(file_name)
    
    return await _ingest_pages(
        file_name, pages, content_hash, model, credentials, allowed_nodes, allowed_relationships,
        chunks_to_combine, token_chunk_size, chunk_overlap, embedding_provider, embedding_model,
        rebuild_communities
    )


async def ingest_from_wikipedia(
    query: str,
    model: str,
    credentials: Neo4jCredentials,
    language: str = "en",
    allowed_nodes: str = None,
    allowed_relationships: str = None,
    chunks_to_combine: int = 5,
    token_chunk_size: int = 500,
    chunk_overlap: int = 20,
    embedding_provider: str = DEFAULT_EMBEDDING_PROVIDER,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    rebuild_communities: bool = True,
) -> dict:
    """Load a Wikipedia article, extract a graph via LLM, and write it into Neo4j.
    If this exact content was already ingested, this is a no-op. If the content
    changed, the old chunks/entities are replaced."""
    
    wiki_file_name, pages = await asyncio.to_thread(get_documents_from_wikipedia, query, language)
    
    if not pages:
        raise ValueError(f"No content extracted from Wikipedia query: {query}")
    
    file_name = f"wikipedia_{query.replace(' ', '_')}"
    content_hash = _hash_pages(pages)
    
    status = await _resolve_existing_document_async(file_name, content_hash, credentials)
    if status == "unchanged":
        return _skipped_result(file_name)
    
    return await _ingest_pages(
        file_name, pages, content_hash, model, credentials, allowed_nodes, allowed_relationships,
        chunks_to_combine, token_chunk_size, chunk_overlap, embedding_provider, embedding_model,
        rebuild_communities
    )