"""One place that decides what reaches the terminal and what goes to the log file.

Modules only create `logger = logging.getLogger(__name__)` and never configure logging.
An entrypoint (cli.py) calls setup_logging() once.

Terminal: progress lines (the PROGRESS logger), this package's warnings, other libraries' errors.
Log file: everything, including this package's DEBUG messages and tool traces.
verbose=True sends everything to the terminal as well."""
import logging
import sys
from pathlib import Path

PACKAGE = __name__.split(".")[0]
PROGRESS = f"{PACKAGE}.progress"
DEFAULT_LOG_FILE = Path("logs") / "pipeline.log"

FILE_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
VERBOSE_FORMAT = "%(levelname)-7s %(name)s: %(message)s"

progress = logging.getLogger(PROGRESS)


class _ConsoleFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == PROGRESS:
            return True
        ours = record.name == PACKAGE or record.name.startswith(f"{PACKAGE}.")
        return record.levelno >= (logging.WARNING if ours else logging.ERROR)


class _ConsoleFormatter(logging.Formatter):
    """Progress lines as they are; problems as one short line, traceback left to the log file."""

    def format(self, record: logging.LogRecord) -> str:
        if record.name == PROGRESS:
            return record.getMessage()
        first_line = (record.getMessage().splitlines() or [""])[0]
        return f"{record.levelname}: {first_line}"


def setup_logging(verbose: bool = False, log_file=DEFAULT_LOG_FILE) -> Path:
    """Configure logging for a command-line run. Safe to call again: earlier handlers are replaced."""
    log_file = Path(log_file)
    log_file.parent.mkdir(parents=True, exist_ok=True)

    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(errors="replace")

    console = logging.StreamHandler(sys.stderr)
    if verbose:
        console.setFormatter(logging.Formatter(VERBOSE_FORMAT))
    else:
        console.addFilter(_ConsoleFilter())
        console.setFormatter(_ConsoleFormatter())

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(FILE_FORMAT))

    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_pipeline_handler", False):
            root.removeHandler(handler)
            handler.close()
    for handler in (console, file_handler):
        handler._pipeline_handler = True
        root.addHandler(handler)
    root.setLevel(logging.INFO)
    logging.getLogger(PACKAGE).setLevel(logging.DEBUG)
    return log_file
