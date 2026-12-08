"""The journal format of spec 001: every line one JSON object, with the `start` and `download` events."""

import asyncio
import io
import json
import logging
import os
import platform
import re
import sys
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from typing import Any, cast

import pytest
from pyrogram import Client

from tests.signed_in import ACCESS_TOKEN, REFRESH_TOKEN, USER_ID, User, sign_in
from ydtb import bot
from ydtb.download_log import logged_download, rss_to_mb
from ydtb.plugins._yt_download import yt_download

PYPROJECT = Path(__file__).parent.parent / 'pyproject.toml'
TS = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z')

# Known strings a failure carries in each place a user or YouTube supplies, none of which may reach the journal
VIDEO_ID = 'Mk7vId0x9Qz'
LINK = f'https://youtu.be/{VIDEO_ID}'
TITLE = 'TitleMarker-7f3a'
CHAT_ID = 4815162342
MESSAGE = 'message-marker-91c2'


def peak() -> int:
    return 42


@pytest.fixture
def journal() -> Iterator[io.StringIO]:
    """Configure logging as the bot does, writing to a stream the test reads, and undo it afterwards."""
    stream = io.StringIO()
    root = logging.getLogger()
    level = root.level
    handler = bot.configure_logging(stream)
    try:
        yield stream
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
        logging.getLogger('ydtb').setLevel(logging.NOTSET)


def lines(text: str) -> list[dict[str, Any]]:
    parsed = [json.loads(line) for line in text.splitlines()]
    assert all(isinstance(line, dict) for line in parsed), parsed
    return parsed


def downloads(text: str) -> list[dict[str, Any]]:
    return [line for line in lines(text) if line['logger'] == 'ydtb.download']


class Broken(Exception):
    pass


def raise_broken() -> None:
    raise Broken(f'{MESSAGE} {LINK}')


@dataclass
class Chat:
    id: int = CHAT_ID


@dataclass
class Message:
    text: str = LINK
    id: int = 7
    chat: Chat = field(default_factory=Chat)
    from_user: User = field(default_factory=User)


class TelegramDown(Exception):
    pass


class FailingClient:
    """Fails the first message the handler sends, as a Telegram outage would, and records the rest."""

    def __init__(self, error: str, workdir: Path) -> None:
        # The user is signed in, so the handler goes on to the download
        sign_in(workdir)
        self.workdir = workdir
        self.error = error
        self.sent: list[str] = []

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> None:
        self.sent.append(text)
        if len(self.sent) == 1:
            raise TelegramDown(self.error)


def test_s001_1_every_record_is_one_json_line_with_ts_level_and_logger(journal: io.StringIO) -> None:
    before = datetime.now(UTC)
    logging.getLogger('ydtb.bot').info('first line\nsecond line')
    logging.getLogger('pytubefix').warning('a %s warning', 'library')
    try:
        raise_broken()
    except Broken:
        logging.getLogger('asyncio').exception('Task failed\nbadly')

    text = journal.getvalue()
    assert text.count('\n') == 3
    records = lines(text)
    assert [(r['level'], r['logger']) for r in records] == [
        ('INFO', 'ydtb.bot'),
        ('WARNING', 'pytubefix'),
        ('ERROR', 'asyncio'),
    ]
    assert records[0]['message'] == 'first line\nsecond line'
    for record in records:
        assert TS.fullmatch(record['ts']), record['ts']
        ts = datetime.fromisoformat(record['ts'])
        assert ts.utcoffset() == timedelta(0)
        assert before - timedelta(seconds=1) <= ts <= datetime.now(UTC)


def test_s001_2_the_start_event_names_the_installed_versions(journal: io.StringIO) -> None:
    bot.log_start()

    [line] = lines(journal.getvalue())
    assert line['event'] == 'start'
    assert line['logger'] == 'ydtb.bot'
    assert line['level'] == 'INFO'
    assert line['versions'] == {
        'ydtb': version('ydtb'),
        'pytubefix': version('pytubefix'),
        'kurigram': version('kurigram'),
        'python': platform.python_version(),
    }


def test_s001_3_a_successful_download_writes_one_ok_event(journal: io.StringIO) -> None:
    with logged_download(peak):
        pass

    [line] = downloads(journal.getvalue())
    assert set(line) == {'ts', 'level', 'logger', 'event', 'outcome', 'peak_rss_mb'}
    assert line['event'] == 'download'
    assert line['level'] == 'INFO'
    assert line['outcome'] == 'ok'
    assert line['peak_rss_mb'] == 42


def test_s001_4_a_failed_download_writes_one_failed_event_with_its_frames(journal: io.StringIO) -> None:
    with pytest.raises(Broken), logged_download(peak):
        raise_broken()

    [line] = downloads(journal.getvalue())
    assert set(line) == {'ts', 'level', 'logger', 'event', 'outcome', 'peak_rss_mb', 'error', 'frames'}
    assert line['event'] == 'download'
    assert line['level'] == 'ERROR'
    assert line['outcome'] == 'failed'
    assert line['error'] == 'tests.test_journal.Broken'
    assert line['peak_rss_mb'] == 42
    frames = line['frames']
    assert all(set(frame) == {'file', 'line', 'function'} for frame in frames), frames
    assert all(isinstance(frame['line'], int) for frame in frames), frames
    functions = [frame['function'] for frame in frames]
    # Outermost first: the test's own frame comes before the function that raised
    assert functions[-1] == 'raise_broken'
    assert functions.index('test_s001_4_a_failed_download_writes_one_failed_event_with_its_frames') < len(functions) - 1


def test_s001_4_the_handlers_failure_frames_run_from_the_handler_to_the_raise(
    journal: io.StringIO, tmp_path: Path
) -> None:
    asyncio.run(yt_download(cast(Client, FailingClient('chat is gone', tmp_path)), Message()))

    [line] = downloads(journal.getvalue())
    assert line['level'] == 'ERROR'
    assert line['outcome'] == 'failed'
    assert line['error'] == 'tests.test_journal.TelegramDown'
    assert isinstance(line['peak_rss_mb'], int)
    assert [frame['function'] for frame in line['frames']] == ['yt_download', 'deliver_video', 'send_message']
    assert [frame['file'] for frame in line['frames']] == [
        'ydtb/plugins/_yt_download.py',
        'ydtb/plugins/_yt_download.py',
        'tests/test_journal.py',
    ]


def failure_frames(journal: io.StringIO) -> list[dict[str, Any]]:
    [line] = downloads(journal.getvalue())
    return cast(list[dict[str, Any]], line['frames'])


def test_s001_5_the_bots_own_frames_are_relative_to_its_package_root(journal: io.StringIO) -> None:
    with pytest.raises(TypeError), logged_download(peak):
        rss_to_mb(cast(int, None), 'linux')

    frames = failure_frames(journal)
    assert frames[-1]['file'] == 'ydtb/download_log.py'
    assert frames[-1]['function'] == 'rss_to_mb'


def test_s001_5_a_file_takes_the_longest_sys_path_entry_holding_it(journal: io.StringIO) -> None:
    # site-packages sits inside the checkout, which pytest puts on sys.path too
    site_packages = next(entry for entry in sys.path if entry.endswith('site-packages'))
    code = compile('raise Broken()', os.path.join(site_packages, 'zzpkg', 'mod.py'), 'exec')

    with pytest.raises(Broken), logged_download(peak):
        exec(code, {'__name__': 'zzpkg.mod', 'Broken': Broken})

    assert failure_frames(journal)[-1]['file'] == 'zzpkg/mod.py'


def test_s001_5_a_file_under_no_sys_path_entry_is_given_by_its_module(journal: io.StringIO) -> None:
    code = compile('raise Broken()', '/nowhere-on-sys-path/secret-user/mod.py', 'exec')

    with pytest.raises(Broken), logged_download(peak):
        exec(code, {'__name__': 'outside.mod', 'Broken': Broken})

    assert failure_frames(journal)[-1]['file'] == 'outside.mod'
    assert 'secret-user' not in journal.getvalue()


@pytest.fixture
def stderr_journal(capsys: pytest.CaptureFixture[str]) -> Iterator[pytest.CaptureFixture[str]]:
    """Restore the root logger after a test that configures logging on the real (captured) stderr.

    A stream handler another test left on the root logger writes to that test's stderr, gone by now, and
    would report the failed write on this one's; it is set aside meanwhile. pytest's own handlers are
    subclasses, and stay.
    """
    root = logging.getLogger()
    level = root.level
    before = list(root.handlers)
    left: list[logging.Handler] = [handler for handler in before if type(handler) is logging.StreamHandler]
    for handler in left:
        root.removeHandler(handler)
    try:
        yield capsys
    finally:
        for added in [handler for handler in root.handlers if handler not in before]:
            root.removeHandler(added)
        for handler in left:
            root.addHandler(handler)
        root.setLevel(level)
        logging.getLogger('ydtb').setLevel(logging.NOTSET)


def test_s001_6_a_failed_download_writes_nothing_private_to_stderr(
    stderr_journal: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    error = f'{MESSAGE} {TITLE} {LINK} chat {CHAT_ID}'
    # Configured here, not in the fixture: the handler takes the stderr that is current when it is made
    bot.configure_logging()

    asyncio.run(yt_download(cast(Client, FailingClient(error, tmp_path)), Message()))

    captured = stderr_journal.readouterr()
    written = captured.err + captured.out
    [line] = downloads(captured.err)
    assert line['outcome'] == 'failed'
    for private in (MESSAGE, TITLE, LINK, VIDEO_ID, str(CHAT_ID), str(USER_ID), ACCESS_TOKEN, REFRESH_TOKEN):
        assert private not in written, private
    assert 'Traceback' not in written
    for absolute in (str(Path.home()), str(Path(__file__).parent.parent), sys.prefix, sys.base_prefix):
        assert absolute not in written, absolute
    assert not any(frame['file'].startswith('/') for frame in line['frames'])


def test_s001_7_a_library_warning_keeps_its_logger_and_text(journal: io.StringIO) -> None:
    logging.getLogger('pyrogram.session.session').warning('Server sent transport error: %s', 404)

    [line] = lines(journal.getvalue())
    assert line['logger'] == 'pyrogram.session.session'
    assert line['level'] == 'WARNING'
    assert line['message'] == 'Server sent transport error: 404'


def test_s001_7_a_library_exception_carries_error_and_frames_and_not_its_text(journal: io.StringIO) -> None:
    library = logging.getLogger('pyrogram.dispatcher')
    try:
        raise_broken()
    except Broken as e:
        # Kurigram's dispatcher logs both ways
        library.exception(e)
        library.error('Unexpected exception raised in MessageHandler:', exc_info=(type(e), e, e.__traceback__))

    text = journal.getvalue()
    first, second = lines(text)
    for line in (first, second):
        assert line['logger'] == 'pyrogram.dispatcher'
        assert line['error'] == 'tests.test_journal.Broken'
        assert line['frames'][-1]['function'] == 'raise_broken'
    assert second['message'] == 'Unexpected exception raised in MessageHandler:'
    assert MESSAGE not in text
    assert LINK not in text


def test_s001_7_a_message_quoting_the_exceptions_repr_leaves_out_its_text(journal: io.StringIO) -> None:
    # asyncio's "Task exception was never retrieved" quotes the exception's repr, which escapes a newline
    # or a quote, so the plain text is not a substring of the message while the link and title still are
    try:
        raise Broken(f'{TITLE} "it\'s"\n{LINK}')
    except Broken as e:
        logging.getLogger('asyncio').error('Task exception was never retrieved\nexception=%r', e, exc_info=True)

    text = journal.getvalue()
    [line] = lines(text)
    assert line['error'] == 'tests.test_journal.Broken'
    assert TITLE not in text
    assert VIDEO_ID not in text


def test_s001_8_kurigram_info_and_the_upload_throttle_wait_stay_out(journal: io.StringIO) -> None:
    session = logging.getLogger('pyrogram.session.session')
    session.info('Session started')
    logging.getLogger('pyrogram').info('Kurigram v2.2.26')
    session.warning(
        '[%s] Waiting for %s seconds before continuing (required by "%s")', 'bot', 5, 'upload.SaveBigFilePart'
    )
    logging.getLogger('ydtb.download').debug('not from INFO on')

    assert journal.getvalue() == ''


def test_s001_9_the_user_gets_the_same_error_message(journal: io.StringIO, tmp_path: Path) -> None:
    client = FailingClient('chat 1001 is gone', tmp_path)

    asyncio.run(yt_download(cast(Client, client), Message()))

    assert client.sent == ['Starting...', 'Error occurred!!\n<i>chat 1001 is gone</i>']


def test_s001_10_no_runtime_dependency_is_added() -> None:
    dependencies = tomllib.loads(PYPROJECT.read_text(encoding='utf-8'))['project']['dependencies']
    names = {re.split(r'[\s<>=@\[]', dependency, maxsplit=1)[0] for dependency in dependencies}
    assert names <= {'imageio-ffmpeg', 'kurigram', 'pytubefix', 'tgcrypto'}, dependencies
