"""Timing traces for the query agent's tools. DEBUG level: they go to the log file, not the terminal."""
import logging
import time
from contextlib import contextmanager

logger = logging.getLogger(__name__)


@contextmanager
def trace_tool(tool_name: str, **kwargs):
    start = time.perf_counter()
    arguments = ", ".join(f"{key}={value!r}" for key, value in kwargs.items())
    logger.debug("tool start: %s(%s)", tool_name, arguments)
    try:
        yield
    finally:
        logger.debug("tool end: %s (%.2fs)", tool_name, time.perf_counter() - start)
