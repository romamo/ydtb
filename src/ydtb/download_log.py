"""The journal's format, and the one event that ends every single-video download.

Every log record is written as one JSON object on one line (`JsonFormatter`): `ts`, `level` and `logger`,
then `event` and its fields for a record the bot writes as an event, or `message` for any other record. A
record with exception information adds `error`, the exception's qualified class, and `frames`, its
traceback, and never the exception's text. The keys are a contract, documented in the README: a log
collector outside the bot reads them and files public issues, so no line names a chat, user, link, video
or title.
"""

import json
import logging
import os
import resource
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from types import TracebackType

LOGGER = logging.getLogger("ydtb.download")

# The record attributes an event's `extra` sets; prefixed so that no library's `extra` collides with them
EVENT_ATTRIBUTE = "ydtb_event"
FIELDS_ATTRIBUTE = "ydtb_fields"

# ru_maxrss counts bytes on macOS and KiB on Linux and the other systems
BYTES_PER_MAXRSS_UNIT = {"darwin": 1}
DEFAULT_BYTES_PER_MAXRSS_UNIT = 1024


def event(name: str, **fields: object) -> dict[str, object]:
    """The `extra` that makes a log call an event: `LOGGER.info(text, extra=event("start", versions=...))`."""
    return {EVENT_ATTRIBUTE: name, FIELDS_ATTRIBUTE: fields}


def error_class(error: BaseException) -> str:
    """The exception's qualified class name: stable across messages, and free of what the message holds."""
    return f"{type(error).__module__}.{type(error).__qualname__}"


def frame_file(filename: str, module: str, path: Sequence[str]) -> str:
    """The frame's file relative to the longest `path` entry holding it, else its module's name.

    Neither form carries an absolute path, so no user name or host directory reaches the journal. A
    filesystem root is not taken as an entry: every absolute path would sit under it.
    """
    if os.path.isabs(filename):
        roots = (os.path.abspath(entry) for entry in path)
        holding = [root for root in roots if os.path.dirname(root) != root and filename.startswith(root + os.sep)]
        if holding:
            return filename[len(max(holding, key=len)) + 1 :].replace(os.sep, "/")
    return module


def frames(traceback: TracebackType | None, path: Sequence[str]) -> list[dict[str, object]]:
    """The traceback's frames, outermost first, each as `{"file", "line", "function"}`."""
    found: list[dict[str, object]] = []
    while traceback is not None:
        frame = traceback.tb_frame
        module = frame.f_globals.get("__name__")
        found.append(
            {
                "file": frame_file(frame.f_code.co_filename, module if isinstance(module, str) else "?", path),
                "line": traceback.tb_lineno,
                "function": frame.f_code.co_name,
            }
        )
        traceback = traceback.tb_next
    return found


class JsonFormatter(logging.Formatter):
    """Write a record as one JSON object on one line.

    It holds no state besides its construction, so worker threads may log through it at once.
    """

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
        }
        error, traceback = (record.exc_info[1], record.exc_info[2]) if record.exc_info else (None, None)
        name = getattr(record, EVENT_ATTRIBUTE, None)
        if isinstance(name, str):
            line["event"] = name
            fields: Mapping[str, object] = getattr(record, FIELDS_ATTRIBUTE)
            line.update(fields)
        else:
            message = record.getMessage()
            # `log.exception(e)` makes the exception's text the message, and asyncio quotes its repr, whose
            # escapes hide the plain text; either may hold a link or a title
            texts = (str(error), repr(error)) if error is not None else ()
            if not any(text and text in message for text in texts):
                line["message"] = message
        if error is not None:
            line["error"] = error_class(error)
            line["frames"] = frames(traceback, sys.path)
        # ASCII only: JSON escapes every line break, U+2028 included, so the object stays on one line
        return json.dumps(line, ensure_ascii=True)


def rss_to_mb(maxrss: int, platform: str) -> int:
    """Convert ru_maxrss, as the platform counts it, to whole MiB."""
    unit = BYTES_PER_MAXRSS_UNIT.get(platform, DEFAULT_BYTES_PER_MAXRSS_UNIT)
    return round(maxrss * unit / (1024 * 1024))


def peak_rss_mb() -> int:
    """The process's peak resident set since it started, an upper bound on any one download's."""
    return rss_to_mb(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, sys.platform)


def outcome_line(error: BaseException | None, peak_mb: int) -> str:
    """The event's message, read by `caplog` and any handler that is not the bot's JSON one."""
    if error is None:
        return f"download outcome=ok peak_rss_mb={peak_mb}"
    return f"download outcome=failed error={error_class(error)} peak_rss_mb={peak_mb}"


class DownloadOutcome:
    """The outcome of one download. The handler reports here a failure it handles itself."""

    def __init__(self) -> None:
        self.error: BaseException | None = None

    def failed(self, error: BaseException) -> None:
        if self.error is None:
            self.error = error


@contextmanager
def logged_download(peak: Callable[[], int] = peak_rss_mb) -> Iterator[DownloadOutcome]:
    """Write exactly one `download` event when the block leaves, however it leaves.

    A failure the handler catches is reported with `DownloadOutcome.failed`; an exception that escapes
    the block (a cancellation, or the error report failing) counts as a failure and is raised on. A
    failure's exception goes on the record, so the formatter adds its `error` and `frames`.
    """
    outcome = DownloadOutcome()
    try:
        yield outcome
    except BaseException as e:
        outcome.failed(e)
        raise
    finally:
        peak_mb = peak()
        line = outcome_line(outcome.error, peak_mb)
        if outcome.error is None:
            LOGGER.info(line, extra=event("download", outcome="ok", peak_rss_mb=peak_mb))
        else:
            LOGGER.error(line, exc_info=outcome.error, extra=event("download", outcome="failed", peak_rss_mb=peak_mb))
