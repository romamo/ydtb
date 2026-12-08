"""The sign-in as a chat sees it: the prompt, Continue, Reset, and what reaches the journal."""

import asyncio
import io
import json
import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest
from pyrogram import Client
from pyrogram.enums import ChatType
from pyrogram.types import ReplyParameters

from tests.signed_in import ACCESS_TOKEN, REFRESH_TOKEN, USER_ID, User, sign_in
from tests.test_oauth import DEVICE_CODE, FakeGoogle, cache_token, google_error, write_pending
from ydtb import bot
from ydtb.plugins import _yt_download
from ydtb.plugins._yt_download import (
    NO_USER,
    NOT_YOUR_SIGN_IN,
    OLD_PROMPT,
    PRIVATE_ONLY,
    REVOKED,
    answer_old_sign_in_button,
    continue_pressed,
    deliver_video,
    pending_links,
    reset_pressed,
    sign_in_locks,
    signed_in,
    yt_download,
)
from ydtb.plugins.oauth import SignInRevoked, TokenFiles

LINK = 'https://youtu.be/dQw4w9WgXcQ'
OTHER_USER_ID = 3141592653
# Pending device code written by write_pending; neither it nor the user code may reach the journal
DEVICE = str(DEVICE_CODE['device_code'])
USER_CODE = str(DEVICE_CODE['user_code'])


@dataclass
class Chat:
    id: int = 555
    type: ChatType = ChatType.PRIVATE


@dataclass
class Message:
    text: str = LINK
    id: int = 7
    chat: Chat = field(default_factory=Chat)
    from_user: User | None = field(default_factory=User)


class TelegramDown(Exception):
    pass


class FakeClient:
    """Records what the bot sends; the download's first message fails, so no test reaches YouTube."""

    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir
        self.sent: list[tuple[str, dict[str, Any]]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> None:
        self.sent.append((text, kwargs))
        if text == 'Starting...':
            raise TelegramDown('the download stops here')

    @property
    def texts(self) -> list[str]:
        return [text for text, _ in self.sent]


class PromptMessage:
    def __init__(self) -> None:
        self.edits: list[tuple[str, dict[str, Any]]] = []

    async def edit_text(self, text: str, **kwargs: Any) -> None:
        self.edits.append((text, kwargs))


class CallbackQuery:
    def __init__(self, data: str, user_id: int = USER_ID) -> None:
        self.data = data
        self.from_user = User(user_id)
        self.message = PromptMessage()
        self.answers: list[str | None] = []

    async def answer(self, text: str | None = None, show_alert: bool | None = None) -> None:
        self.answers.append(text)


@pytest.fixture(autouse=True)
def no_pending_links() -> Iterator[None]:
    yield
    pending_links.clear()
    sign_in_locks.clear()


@pytest.fixture
def journal() -> Iterator[io.StringIO]:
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


def journal_lines(journal: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in journal.getvalue().splitlines()]


def files(workdir: Path, user_id: int = USER_ID) -> TokenFiles:
    return TokenFiles.of(workdir, user_id)


def press(query: CallbackQuery, workdir: Path, google: FakeGoogle, handler: Any = continue_pressed) -> None:
    asyncio.run(handler(cast(Client, FakeClient(workdir)), query, post=google))


def test_a_user_without_a_token_gets_the_device_code_and_nothing_is_downloaded(
    tmp_path: Path, journal: io.StringIO
) -> None:
    write_pending(files(tmp_path).device, expires=time.time() + 600)
    client = FakeClient(tmp_path)
    message = Message()

    asyncio.run(yt_download(cast(Client, client), message))

    [(text, kwargs)] = client.sent
    assert USER_CODE in text
    assert 'https://www.google.com/device' in text
    buttons = [button.callback_data for button in kwargs['reply_markup'].inline_keyboard[0]]
    assert buttons == [f'oauth_continue:{USER_ID}', f'oauth_reset:{USER_ID}']
    assert pending_links[USER_ID] is cast(Any, message)
    # A prompt is no download, so it writes no download event
    assert journal_lines(journal) == []


def test_a_message_without_a_user_is_told_a_sign_in_needs_one(tmp_path: Path) -> None:
    client = FakeClient(tmp_path)

    asyncio.run(yt_download(cast(Client, client), Message(from_user=None)))

    assert client.texts == [NO_USER]
    assert not (tmp_path / 'tokens').exists()


def test_a_signed_in_user_goes_straight_to_the_download(tmp_path: Path) -> None:
    sign_in(tmp_path)
    client = FakeClient(tmp_path)

    asyncio.run(yt_download(cast(Client, client), Message()))

    assert client.texts[0] == 'Starting...'


def test_continue_after_approval_downloads_the_link_that_started_the_sign_in(tmp_path: Path) -> None:
    write_pending(files(tmp_path).device, expires=time.time() + 600)
    client = FakeClient(tmp_path)
    asyncio.run(yt_download(cast(Client, client), Message()))
    query = CallbackQuery(f'oauth_continue:{USER_ID}')
    google = FakeGoogle({'access_token': 'access-1', 'refresh_token': 'refresh-1', 'expires_in': 3600})

    asyncio.run(continue_pressed(cast(Client, client), query, post=google))

    assert query.message.edits[0][0] == 'Signed in. Downloading your link...'
    # The resumed download got as far as its first message
    assert client.texts[-2:] == ['Starting...', 'Error occurred!!\n<i>the download stops here</i>']
    assert USER_ID not in pending_links
    assert files(tmp_path).token.exists()


def test_continue_with_no_link_waiting_asks_for_one(tmp_path: Path) -> None:
    write_pending(files(tmp_path).device, expires=time.time() + 600)
    query = CallbackQuery(f'oauth_continue:{USER_ID}')

    press(query, tmp_path, FakeGoogle({'access_token': 'a', 'refresh_token': 'r', 'expires_in': 3600}))

    assert query.message.edits[0][0] == 'Signed in. Send a YouTube link to download.'


def test_continue_before_approval_says_so_and_keeps_the_prompt(tmp_path: Path) -> None:
    write_pending(files(tmp_path).device, expires=time.time() + 600)
    query = CallbackQuery(f'oauth_continue:{USER_ID}')

    press(query, tmp_path, FakeGoogle(google_error(428, 'authorization_pending')))

    assert 'not approved the code yet' in str(query.answers[0])
    assert query.message.edits == []
    assert files(tmp_path).device.exists()


def test_continue_with_an_expired_code_puts_a_new_code_in_the_prompt(tmp_path: Path) -> None:
    write_pending(files(tmp_path).device, expires=time.time() + 600)
    query = CallbackQuery(f'oauth_continue:{USER_ID}')

    press(query, tmp_path, FakeGoogle(google_error(400, 'expired_token'), {**DEVICE_CODE, 'user_code': 'NEW-CODE'}))

    assert 'expired or was denied' in str(query.answers[0])
    [(text, kwargs)] = query.message.edits
    assert 'NEW-CODE' in text
    assert kwargs['reply_markup'].inline_keyboard[0][0].callback_data == f'oauth_continue:{USER_ID}'


def test_continue_when_already_signed_in_says_so(tmp_path: Path) -> None:
    sign_in(tmp_path)
    query = CallbackQuery(f'oauth_continue:{USER_ID}')

    press(query, tmp_path, FakeGoogle())

    assert 'already signed in' in str(query.answers[0])


@pytest.mark.parametrize('handler', [continue_pressed, reset_pressed])
def test_another_users_press_is_refused_and_touches_nothing(tmp_path: Path, handler: Any) -> None:
    write_pending(files(tmp_path).device, expires=time.time() + 600)
    query = CallbackQuery(f'oauth_continue:{USER_ID}', user_id=OTHER_USER_ID)
    google = FakeGoogle()

    press(query, tmp_path, google, handler)

    assert query.answers == [NOT_YOUR_SIGN_IN]
    assert google.requests == []
    assert query.message.edits == []
    assert not files(tmp_path, OTHER_USER_ID).device.exists()
    assert files(tmp_path).device.exists()


def test_reset_shows_a_new_code_and_keeps_the_waiting_link(tmp_path: Path) -> None:
    sign_in(tmp_path)
    pending_links[USER_ID] = cast(Any, Message())
    query = CallbackQuery(f'oauth_reset:{USER_ID}')

    press(query, tmp_path, FakeGoogle({**DEVICE_CODE, 'user_code': 'NEW-CODE'}), reset_pressed)

    [(text, _)] = query.message.edits
    assert 'NEW-CODE' in text
    assert not files(tmp_path).token.exists()
    assert USER_ID in pending_links


def test_buttons_of_prompts_from_earlier_versions_are_answered(tmp_path: Path) -> None:
    query = CallbackQuery('oauth_continue')

    asyncio.run(answer_old_sign_in_button(cast(Client, FakeClient(tmp_path)), cast(Any, query)))

    assert query.answers == [OLD_PROMPT]


def test_a_sign_in_failure_tells_the_user_and_writes_no_token_or_code(tmp_path: Path, journal: io.StringIO) -> None:
    write_pending(files(tmp_path).device, expires=time.time() + 600)
    query = CallbackQuery(f'oauth_continue:{USER_ID}')

    press(query, tmp_path, FakeGoogle(google_error(500, f'backend_error {DEVICE} {USER_CODE}')))

    assert 'Could not reach Google' in str(query.answers[0])
    [line] = journal_lines(journal)
    assert line['logger'] == 'ydtb.sign_in'
    assert line['error'] == 'urllib.error.HTTPError'
    assert 'event' not in line
    for private in (DEVICE, USER_CODE, str(USER_ID)):
        assert private not in journal.getvalue(), private


def test_an_unreadable_token_is_dropped_and_a_new_code_offered(tmp_path: Path, journal: io.StringIO) -> None:
    token = sign_in(tmp_path).token
    token.write_text(f'{{"access_token": "{ACCESS_TOKEN}", "refresh_token": "{REFRESH_TOKEN}"', encoding='utf-8')
    write_pending(files(tmp_path).device, expires=time.time() + 600)
    client = FakeClient(tmp_path)

    asyncio.run(yt_download(cast(Client, client), Message()))

    [text] = client.texts
    assert text.startswith(REVOKED)
    assert USER_CODE in text
    assert not token.exists()
    assert USER_ID in pending_links
    [line] = journal_lines(journal)
    assert line['logger'] == 'ydtb.sign_in'
    assert line['error'] == 'json.decoder.JSONDecodeError'
    assert 'event' not in line
    for private in (ACCESS_TOKEN, REFRESH_TOKEN, str(USER_ID), DEVICE, USER_CODE):
        assert private not in journal.getvalue(), private


def test_reset_works_on_an_unreadable_token(tmp_path: Path) -> None:
    sign_in(tmp_path).token.write_text('{"access_tok', encoding='utf-8')
    query = CallbackQuery(f'oauth_reset:{USER_ID}')

    press(query, tmp_path, FakeGoogle({**DEVICE_CODE, 'user_code': 'NEW-CODE'}), reset_pressed)

    [(text, _)] = query.message.edits
    assert 'NEW-CODE' in text
    assert not files(tmp_path).token.exists()


def test_the_sign_in_handlers_are_registered_for_the_new_and_old_buttons() -> None:
    patterns = {
        handler.__name__: cast(Any, handler).handlers[0][0].filters.p.pattern
        for handler in (
            _yt_download.handle_continue_button,
            _yt_download.handle_reset_button,
            _yt_download.answer_old_sign_in_button,
        )
    }
    assert patterns == {
        'handle_continue_button': r'^oauth_continue:\d+$',
        'handle_reset_button': r'^oauth_reset:\d+$',
        'answer_old_sign_in_button': '^oauth_(continue|reset)$',
    }


def test_a_group_never_sees_a_sign_in_code(tmp_path: Path) -> None:
    write_pending(files(tmp_path).device, expires=time.time() + 600)
    client = FakeClient(tmp_path)

    asyncio.run(yt_download(cast(Client, client), Message(chat=Chat(id=-100777, type=ChatType.SUPERGROUP))))

    assert client.texts == [PRIVATE_ONLY]
    assert USER_CODE not in PRIVATE_ONLY
    assert USER_ID not in pending_links


GROUP = Chat(id=-100777, type=ChatType.SUPERGROUP)
REPLY = ReplyParameters(message_id=7)


def test_a_group_link_from_a_signed_out_user_requests_no_code(tmp_path: Path) -> None:
    client = FakeClient(tmp_path)
    # Any request to Google would find no answer and fail the check
    google = FakeGoogle()

    result = asyncio.run(signed_in(cast(Client, client), Message(chat=GROUP), REPLY, post=google))

    assert result is None
    assert client.texts == [PRIVATE_ONLY]
    assert google.requests == []
    assert not files(tmp_path).device.exists()
    assert USER_ID not in pending_links


def test_a_group_link_tells_a_user_whose_token_was_revoked(tmp_path: Path) -> None:
    token = files(tmp_path).token
    cache_token(token, expires=time.time() - 60)
    client = FakeClient(tmp_path)
    # The refresh of the expired token is refused; a request for a device code would find no answer
    google = FakeGoogle(google_error(400, 'invalid_grant'))

    result = asyncio.run(signed_in(cast(Client, client), Message(chat=GROUP), REPLY, post=google))

    assert result is None
    assert client.texts == [REVOKED + PRIVATE_ONLY]
    assert len(google.requests) == 1
    assert not token.exists()
    assert not files(tmp_path).device.exists()


class DownloadingClient(FakeClient):
    """Lets the download start: the bot's messages are sent and can be edited."""

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> Any:
        self.sent.append((text, kwargs))
        return PromptMessage()


def test_the_stream_choice_runs_on_the_users_lock_and_a_refusal_drops_the_token(tmp_path: Path) -> None:
    token = sign_in(tmp_path).token
    locked: list[bool] = []

    async def deliver() -> None:
        lock = asyncio.Lock()

        class Video:
            """Opens fine; reading the formats refreshes the token, which Google refuses."""

            def __init__(self, url: str, **kwargs: Any) -> None:
                self.fallback_clients = ['TV']
                self.vid_info = {'playabilityStatus': {'status': 'OK'}}

            @property
            def streams(self) -> Any:
                locked.append(lock.locked())
                raise google_error(401, 'unauthorized')

        await deliver_video(
            cast(Client, DownloadingClient(tmp_path)), Message(), REPLY, files(tmp_path), lock, open_youtube=Video
        )

    with pytest.raises(SignInRevoked, match='Send the link again to sign in'):
        asyncio.run(deliver())

    assert locked == [True]
    assert not token.exists()


def test_a_signed_in_user_downloads_in_a_group_too(tmp_path: Path) -> None:
    sign_in(tmp_path)
    client = FakeClient(tmp_path)

    asyncio.run(yt_download(cast(Client, client), Message(chat=Chat(id=-100777, type=ChatType.SUPERGROUP))))

    assert client.texts[0] == 'Starting...'


def test_a_double_press_of_continue_keeps_the_granted_token(tmp_path: Path) -> None:
    write_pending(files(tmp_path).device, expires=time.time() + 600)
    client = FakeClient(tmp_path)
    first, second = CallbackQuery(f'oauth_continue:{USER_ID}'), CallbackQuery(f'oauth_continue:{USER_ID}')
    # Google grants the code once; a second exchange would find no answer left and fail the press
    google = FakeGoogle({'access_token': 'access-1', 'refresh_token': 'refresh-1', 'expires_in': 3600})

    async def both() -> None:
        await asyncio.gather(
            continue_pressed(cast(Client, client), first, post=google),
            continue_pressed(cast(Client, client), second, post=google),
        )

    asyncio.run(both())

    assert len(google.requests) == 1
    assert files(tmp_path).token.exists()
    assert 'already signed in' in str(second.answers[0])
