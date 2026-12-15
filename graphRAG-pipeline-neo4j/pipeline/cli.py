"""Command line entrypoint.

    python -m pipeline.cli scan https://github.com/owner/repo --dry-run
    python -m pipeline.cli scan C:/path/to/project
    python -m pipeline.cli ingest app.py db.py
    python -m pipeline.cli serve
    python -m pipeline.cli ask "which functions build SQL from user input?"

Add --verbose to see every log message in the terminal."""
import argparse
import asyncio
import logging
import sys

from . import ingest, retrieve
from .ingestion.scan import ScanOptions, estimate, scan
from .retrievals.retrieve import get_neo4j_credentials
from .shared.constants import (
    CHAT_DEFAULT_MODE, DEFAULT_EMBEDDING_MODEL, DEFAULT_EMBEDDING_PROVIDER, DEFAULT_LLM_MODEL,
    SCAN_DEFAULT_TOKEN_BUDGET, SCAN_MAX_FILES,
)
from .shared.logging_setup import progress, setup_logging
from .shared.report import file_status, format_answer, format_estimate, format_findings, format_scan

logger = logging.getLogger(__name__)


async def _ingest_files(paths, model, root_dir) -> int:
    credentials = get_neo4j_credentials()
    findings, failed = [], 0
    for number, path in enumerate(paths, 1):
        label = f"[{number}/{len(paths)}] {path}"
        progress.info(f"{label} ...")
        try:
            result = await ingest(path, model, credentials, root_dir=root_dir)
        except Exception as e:
            logger.debug("Ingest failed for %s", path, exc_info=True)
            progress.info(f"{label}  failed: {e}")
            failed += 1
            continue
        analysis = result.get("analysis") or {}
        failed += analysis.get("status") == "failed"
        findings.extend(analysis.get("items", []))
        progress.info(f"{label}  {file_status(result)}")
    print("\n" + format_findings(findings))
    return 1 if failed else 0


def _scan(args) -> int:
    options = ScanOptions(
        ref=args.ref, token_budget=args.max_tokens, max_files=args.max_files, review_all=args.review_all,
        rules_only=args.rules_only, include_docs=args.docs,
        check_dependencies=not args.no_deps, summarize=args.summaries, communities=args.communities,
    )
    if args.dry_run:
        print(format_estimate(estimate(args.target, args.model, options), args.max_tokens))
        return 0
    result = asyncio.run(scan(args.target, args.model, get_neo4j_credentials(), options))
    print("\n" + format_scan(result))
    return 1 if result.status == "failed" else 0


def _serve(args) -> int:
    import uvicorn

    from .api.main import create_app

    app = create_app()
    progress.info(f"API on http://{args.host}:{args.port} (docs at /docs)")
    uvicorn.run(app, host=args.host, port=args.port, log_config=None)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="pipeline", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--model", default=DEFAULT_LLM_MODEL, help="LLM_MODEL_CONFIG_* key (default: %(default)s)")
    common.add_argument("--verbose", action="store_true", help="show all log messages")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest_parser = commands.add_parser("ingest", parents=[common], help="ingest files and report findings")
    ingest_parser.add_argument("paths", nargs="+")
    ingest_parser.add_argument("--root", help="project root, so files are stored by relative path")

    scan_parser = commands.add_parser("scan", parents=[common], help="scan a folder, zip or GitHub repository")
    scan_parser.add_argument("target", help="folder, .zip file or GitHub URL")
    scan_parser.add_argument("--dry-run", action="store_true", help="estimate tokens; no Neo4j or LLM calls")
    scan_parser.add_argument("--max-tokens", type=int, default=SCAN_DEFAULT_TOKEN_BUDGET,
                             help="stop LLM review after this many tokens (default: %(default)s)")
    scan_parser.add_argument("--max-files", type=int, default=SCAN_MAX_FILES, help="default: %(default)s")
    scan_parser.add_argument("--ref", help="branch, tag or commit of a GitHub repository")
    scan_parser.add_argument("--review-all", action="store_true", help="review every function, not only risky ones")
    scan_parser.add_argument("--rules-only", action="store_true", help="free rule scan, no LLM")
    scan_parser.add_argument("--no-deps", action="store_true",
                             help="skip the dependency check (it sends package names and versions to osv.dev)")
    scan_parser.add_argument("--docs", action="store_true", help="also ingest .md/.rst files (costs more tokens)")
    scan_parser.add_argument("--summaries", action="store_true", help="LLM summaries of functions (more tokens)")
    scan_parser.add_argument("--communities", action="store_true", help="community detection (needs Neo4j GDS)")

    serve_parser = commands.add_parser("serve", parents=[common], help="run the HTTP API")
    serve_parser.add_argument("--host", default="127.0.0.1", help="default: %(default)s")
    serve_parser.add_argument("--port", type=int, default=8000)

    ask_parser = commands.add_parser("ask", parents=[common], help="ask a question about what was ingested")
    ask_parser.add_argument("question")
    ask_parser.add_argument("--mode", default=CHAT_DEFAULT_MODE)

    args = parser.parse_args(argv)
    log_file = setup_logging(verbose=args.verbose)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    try:
        if args.command == "ingest":
            code = asyncio.run(_ingest_files(args.paths, args.model, args.root))
        elif args.command == "serve":
            code = _serve(args)
        elif args.command == "scan":
            code = _scan(args)
        else:
            result = retrieve(args.question, args.mode, get_neo4j_credentials(),
                              DEFAULT_EMBEDDING_PROVIDER, DEFAULT_EMBEDDING_MODEL, args.model)
            print(format_answer(result))
            code = 0
    except Exception as e:
        logger.debug("Command failed", exc_info=True)
        print(f"Error: {e}", file=sys.stderr)
        code = 1
    sys.stdout.flush()
    print(f"\nFull log: {log_file}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
