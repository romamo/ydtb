"""The one journal line that ends every single-video download.

The line is `download outcome=ok peak_rss_mb=<n>` or
`download outcome=failed error=<module.Class> peak_rss_mb=<n>`, key=value pairs a journal reader parses
without a pattern per field. It names no chat, user, link, video or title: it is turned into public issues.
"""

import logging
import resource
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager

LOGGER = logging.getLogger("ydtb.download")

# ru_maxrss counts bytes on macOS and KiB on Linux and the other systems
BYTES_PER_MAXRSS_UNIT = {"darwin": 1}
DEFAULT_BYTES_PER_MAXRSS_UNIT = 1024


def rss_to_mb(maxrss: int, platform: str) -> int:
    """Convert ru_maxrss, as the platform counts it, to whole MiB."""
    unit = BYTES_PER_MAXRSS_UNIT.get(platform, DEFAULT_BYTES_PER_MAXRSS_UNIT)
    return round(maxrss * unit / (1024 * 1024))


def peak_rss_mb() -> int:
    """The process's peak resident set since it started, an upper bound on any one download's."""
    return rss_to_mb(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, sys.platform)


def error_class(error: BaseException) -> str:
    """The exception's qualified class name: stable across messages, and free of what the message holds."""
    return f"{type(error).__module__}.{type(error).__qualname__}"


def outcome_line(error: BaseException | None, peak_mb: int) -> str:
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
    """Write exactly one outcome line when the block leaves, however it leaves.

    A failure the handler catches is reported with `DownloadOutcome.failed`; an exception that escapes
    the block (a cancellation, or the error report failing) counts as a failure and is raised on.
    """
    outcome = DownloadOutcome()
    try:
        yield outcome
    except BaseException as e:
        outcome.failed(e)
        raise
    finally:
        line = outcome_line(outcome.error, peak())
        if outcome.error is None:
            LOGGER.info(line)
        else:
            LOGGER.error(line)
