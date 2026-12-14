"""Offline tests: document identity bugs, terminal vs file logging, findings report."""
import logging

import pytest

from pipeline.graphdb.graphDB_dataAccess import graphDBdataAccess
from pipeline.ingestion.ingest import _url_document_name
from pipeline.shared.logging_setup import progress, setup_logging
from pipeline.shared.report import file_status, format_findings


class BrokenGraph:
    _database = "neo4j"

    def query(self, *args, **kwargs):
        raise ConnectionError("database is down")


def test_hash_lookup_failure_is_not_read_as_a_new_document():
    with pytest.raises(ConnectionError):
        graphDBdataAccess(BrokenGraph()).get_document_content_hash("a.py")


def test_pages_with_the_same_last_segment_get_different_names():
    assert _url_document_name("https://a.com/x/index.html") != _url_document_name("https://b.com/index.html")
    assert _url_document_name("https://a.com/docs/#intro") == "https://a.com/docs/"


def test_long_urls_stay_short_and_distinct():
    first, second = (_url_document_name("https://a.com/" + "x" * 300 + end) for end in "12")
    assert len(first) <= 255 and first != second


@pytest.fixture
def restore_logging():
    root, package = logging.getLogger(), logging.getLogger("pipeline")
    handlers, levels = list(root.handlers), (root.level, package.level)
    yield
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(levels[0])
    package.setLevel(levels[1])


def test_terminal_gets_progress_and_problems_only(tmp_path, capsys, restore_logging):
    log_file = setup_logging(log_file=tmp_path / "run.log")
    progress.info("[1/1] app.py  2 findings")
    logging.getLogger("pipeline.graphdb").info("internal detail")
    logging.getLogger("pipeline.graphdb").debug("tool trace")
    logging.getLogger("pipeline.graphdb").warning("rate limited")
    logging.getLogger("neo4j.notifications").warning("library noise")

    terminal = capsys.readouterr().err
    assert terminal.splitlines() == ["[1/1] app.py  2 findings", "WARNING: rate limited"]
    saved = log_file.read_text(encoding="utf-8")
    for message in ("internal detail", "tool trace", "rate limited", "library noise"):
        assert message in saved


def test_verbose_shows_everything(tmp_path, capsys, restore_logging):
    setup_logging(verbose=True, log_file=tmp_path / "run.log")
    logging.getLogger("pipeline.graphdb").debug("tool trace")
    assert "tool trace" in capsys.readouterr().err


def _finding(severity, line):
    return {"severity": severity, "file": "app.py", "start_line": line, "title": f"issue {line}", "fix": "fix it"}


def test_report_lists_most_severe_first():
    text = format_findings([_finding("low", 1), _finding("critical", 9)])
    assert text.startswith("FINDINGS (2: 1 critical, 1 low)")
    assert text.index("app.py:9") < text.index("app.py:1")


def test_file_status():
    assert file_status({"status": "skipped"}) == "skipped, unchanged"
    assert file_status({"analysis": {"status": "ok", "findings": 1}}) == "1 finding"
    assert "boom" in file_status({"analysis": {"status": "failed", "error": "boom"}})
