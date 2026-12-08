import asyncio
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest
from pyrogram import Client
from pytubefix.exceptions import VideoUnavailable

from tests.signed_in import User, sign_in
from ydtb.bot import configure_logging
from ydtb.download_log import logged_download, rss_to_mb
from ydtb.plugins._yt_download import yt_download

LOGGER = 'ydtb.download'
PEAK_MB = 42


def peak() -> int:
    return PEAK_MB


def logged(caplog: pytest.LogCaptureFixture) -> list[tuple[int, str]]:
    return [(record.levelno, record.getMessage()) for record in caplog.records if record.name == LOGGER]


def test_a_successful_download_logs_one_ok_line(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)

    with logged_download(peak):
        pass

    assert logged(caplog) == [(logging.INFO, 'download outcome=ok peak_rss_mb=42')]


def test_a_handled_failure_logs_its_class_and_never_its_message(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)

    with logged_download(peak) as outcome:
        outcome.failed(VideoUnavailable('dQw4w9WgXcQ'))

    assert logged(caplog) == [
        (logging.ERROR, 'download outcome=failed error=pytubefix.exceptions.VideoUnavailable peak_rss_mb=42')
    ]


class Broken(Exception):
    pass


def test_an_exception_escaping_the_handler_is_logged_as_a_failure(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)

    with pytest.raises(Broken), logged_download(peak):
        raise Broken('https://youtu.be/dQw4w9WgXcQ')

    assert logged(caplog) == [
        (logging.ERROR, 'download outcome=failed error=tests.test_download_log.Broken peak_rss_mb=42')
    ]


def test_a_cancelled_download_is_not_logged_as_ok(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)

    with pytest.raises(asyncio.CancelledError), logged_download(peak):
        raise asyncio.CancelledError

    assert logged(caplog) == [
        (logging.ERROR, 'download outcome=failed error=asyncio.exceptions.CancelledError peak_rss_mb=42')
    ]


def test_the_first_failure_is_logged_when_reporting_it_fails_too(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)

    with pytest.raises(Broken), logged_download(peak) as outcome:
        outcome.failed(VideoUnavailable('dQw4w9WgXcQ'))
        raise Broken

    assert logged(caplog) == [
        (logging.ERROR, 'download outcome=failed error=pytubefix.exceptions.VideoUnavailable peak_rss_mb=42')
    ]


@pytest.mark.parametrize(
    ('maxrss', 'platform', 'mb'),
    [
        (150 * 1024, 'linux', 150),  # Linux counts KiB
        (150 * 1024 * 1024, 'darwin', 150),  # macOS counts bytes
        (150 * 1024 + 700, 'linux', 151),
    ],
)
def test_peak_rss_is_converted_to_mb_per_platform(maxrss: int, platform: str, mb: int) -> None:
    assert rss_to_mb(maxrss, platform) == mb


class TelegramDown(Exception):
    pass


@dataclass
class Chat:
    id: int = 1001


@dataclass
class Message:
    text: str = 'https://youtu.be/dQw4w9WgXcQ'
    id: int = 7
    chat: Chat = field(default_factory=Chat)
    from_user: User = field(default_factory=User)


class FailingClient:
    """Fails the first message the handler sends, as a Telegram outage would, and records the rest."""

    def __init__(self, workdir: Path) -> None:
        # The user is signed in, so the handler goes on to the download
        sign_in(workdir)
        self.workdir = workdir
        self.sent: list[str] = []

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> None:
        if not self.sent:
            self.sent.append(text)
            raise TelegramDown('chat 1001 is gone')
        self.sent.append(text)


def test_a_failed_download_in_the_handler_logs_one_line_and_still_tells_the_user(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    client = FailingClient(tmp_path)

    asyncio.run(yt_download(cast(Client, client), Message()))

    [(level, line)] = logged(caplog)
    assert level == logging.ERROR
    assert re.fullmatch(r'download outcome=failed error=tests\.test_download_log\.TelegramDown peak_rss_mb=\d+', line)
    assert client.sent == ['Starting...', 'Error occurred!!\n<i>chat 1001 is gone</i>']


def test_the_bot_lets_the_download_line_through_and_keeps_kurigram_quiet() -> None:
    try:
        configure_logging()

        assert logging.getLogger(LOGGER).isEnabledFor(logging.INFO)
        assert not logging.getLogger('pyrogram.session').isEnabledFor(logging.INFO)
    finally:
        logging.getLogger('ydtb').setLevel(logging.NOTSET)
