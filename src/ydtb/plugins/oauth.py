"""Google's device-code sign-in, one YouTube token per Telegram user.

The tokens are those of pytubefix's TV client. The only line logged here is the fixed message of a
dropped token file with its error class and frames: a token, a device code or a user code never
reaches the journal.
"""

import json
import logging
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any
from urllib.error import HTTPError

from pytubefix import request
from pytubefix.innertube import InnerTube, _client_id, _client_secret

DEVICE_CODE_URL = 'https://oauth2.googleapis.com/device/code'
TOKEN_URL = 'https://oauth2.googleapis.com/token'

# Sends a JSON POST to a Google OAuth endpoint and returns the response body.
# Raises HTTPError when Google answers with an error status; its body is a JSON object with an `error` key
PostJson = Callable[[str, dict[str, str]], bytes]

# Seconds to wait for Google to answer one OAuth request
GOOGLE_TIMEOUT = 30

# Only the bot's own OS user may read the tokens folder and the files in it
PRIVATE_DIR = 0o700
PRIVATE_FILE = 0o600


class AuthorizationPending(Exception):
    """The user has not approved the device code yet."""


class DeviceCodeRejected(Exception):
    """The device code expired, is unknown, or the user denied access; a new code is needed."""


class SignInRequired(Exception):
    """pytubefix asked for a device sign-in on its own; the bot runs the sign-in in the chat instead."""


class SignInRevoked(Exception):
    """Google or YouTube refused the user's token while a video was opened; the token is dropped."""


class UnreadableToken(Exception):
    """The token file is JSON, but not the object pytubefix reads a token from."""


# Failures to read a token file: it is cut short or not text (a crash mid-write on an older version,
# a full disk), or holds no token pytubefix can read
UNREADABLE_TOKEN_ERRORS = (json.JSONDecodeError, UnicodeDecodeError, UnreadableToken)

# The sign-in's journal lines carry a fixed message and the error's class and frames, never its text.
# Only the name lives here: a Logger at module level would make this module look like a handler module
SIGN_IN_LOGGER_NAME = 'ydtb.sign_in'

_PENDING_ERRORS = {'authorization_pending', 'slow_down'}
_REJECTED_ERRORS = {'expired_token', 'invalid_grant', 'access_denied'}


@dataclass(frozen=True)
class TokenFiles:
    """Where one Telegram user's token and pending device code are kept."""

    token: Path
    device: Path

    @classmethod
    def of(cls, workdir: str | Path, user_id: int) -> 'TokenFiles':
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError(f'Not a Telegram user id: {user_id!r}')
        folder = Path(workdir) / 'tokens'
        return cls(token=folder / f'{user_id}.json', device=folder / f'd{user_id}.json')

    def make_folder(self) -> None:
        """Create the tokens folder readable by the bot's user alone, and narrow it if it already exists."""
        folder = self.token.parent
        folder.mkdir(mode=PRIVATE_DIR, parents=True, exist_ok=True)
        folder.chmod(PRIVATE_DIR)


@dataclass(frozen=True)
class DevicePrompt:
    """What the user enters at Google to approve the bot."""

    url: str
    code: str


def post_json(url: str, data: dict[str, str]) -> bytes:
    response = request._execute_request(
        url, 'POST', headers={'Content-Type': 'application/json'}, data=data, timeout=GOOGLE_TIMEOUT
    )
    body: bytes = response.read()
    return body


def error_code(error: HTTPError) -> str | None:
    """The `error` of a Google OAuth error body, or None when the body is no such JSON object (an HTML 5xx page)."""
    try:
        body: Any = json.loads(error.read())
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    code = body.get('error')
    return code if isinstance(code, str) else None


def is_revoked(error: HTTPError) -> bool:
    """Whether an answer refuses the token itself: an unauthorized request, or a refresh token Google revoked."""
    return error.code == 401 or (error.code == 400 and error_code(error) == 'invalid_grant')


def _write_private(path: Path, data: dict[str, Any]) -> None:
    """Write JSON to a file only the bot's user can read, replacing it at once so no reader sees half of it."""
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.')
    try:
        os.fchmod(fd, PRIVATE_FILE)
        with open(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def check_token_file(path: Path) -> None:
    """Raise one of UNREADABLE_TOKEN_ERRORS unless the file holds a token as pytubefix reads it."""
    data: Any = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise UnreadableToken('the token file is not a JSON object')
    access_token = data.get('access_token')
    if 'access_token' not in data or not (access_token is None or isinstance(access_token, str)):
        raise UnreadableToken('the token file has no access token field')
    if access_token and not (isinstance(data.get('refresh_token'), str) and _is_number(data.get('expires'))):
        raise UnreadableToken('the token file has an access token without its refresh token or expiry')


class OauthInnerTube(InnerTube):  # type: ignore[misc]  # pytubefix ships no type hints
    access_token: str | None
    refresh_token: str | None
    # Epoch seconds
    expires: float | None

    def __init__(self, files: TokenFiles, post: PostJson = post_json) -> None:
        # Set before InnerTube.__init__, which refreshes a cached token through refresh_bearer_token
        self._post = post
        self.files = files
        # True when the cached token can never work again (Google refused its refresh for good, or the
        # file holds no readable token), so the user has to sign in again
        self.revoked = False
        files.make_folder()
        if files.token.exists():
            try:
                check_token_file(files.token)
            except UNREADABLE_TOKEN_ERRORS as e:
                # Read as a revoked sign-in rather than locking the user out until the owner deletes the file
                logging.getLogger(SIGN_IN_LOGGER_NAME).warning('unreadable token file dropped', exc_info=e)
                files.token.unlink()
                self.revoked = True
        try:
            super().__init__('ANDROID_VR', True, True, str(files.token))
        except HTTPError as e:
            # A revoked or expired refresh token can never be refreshed again:
            # drop the cached token so the device flow starts over
            if e.code != 400 or error_code(e) != 'invalid_grant':
                raise
            files.token.unlink()
            self.revoked = True
            super().__init__('ANDROID_VR', True, True, str(files.token))

    def has_bearer_token(self) -> bool:
        return bool(self.access_token)

    def cache_tokens(self) -> None:
        _write_private(
            self.files.token,
            {
                'access_token': self.access_token,
                'refresh_token': self.refresh_token,
                'expires': self.expires,
                'visitorData': self.access_visitorData,
                'po_token': self.access_po_token,
            },
        )

    def refresh_bearer_token(self, force: bool = False) -> None:
        """Refresh the access token when it has expired; the same request as pytubefix's, sent through `post`."""
        if not self.use_oauth:
            return
        if self.expires is not None and self.expires > time.time() and not force:
            return
        if self.refresh_token is None:
            raise ValueError('The cached token has an access token but no refresh token')
        # Subtracting 30 seconds is arbitrary to avoid potential time discrepancies
        start_time = int(time.time() - 30)
        response_data = json.loads(
            self._post(
                TOKEN_URL,
                {
                    'client_id': _client_id,
                    'client_secret': _client_secret,
                    'grant_type': 'refresh_token',
                    'refresh_token': self.refresh_token,
                },
            )
        )
        self.access_token = response_data['access_token']
        self.expires = start_time + response_data['expires_in']
        self.cache_tokens()

    def request_bearer_token(self) -> DevicePrompt:
        """Return the verification URL and user code of the pending device code, requesting one if needed."""
        # Subtracting 30 seconds is arbitrary to avoid potential time discrepancies
        start_time = int(time.time() - 30)
        device_file = self.files.device
        if device_file.exists():
            try:
                pending: Any = json.loads(device_file.read_text(encoding='utf-8'))
            except json.JSONDecodeError:
                pending = None
            if isinstance(pending, dict) and pending.get('expires', 0) >= start_time:
                return DevicePrompt(url=pending['verification_url'], code=pending['user_code'])
            device_file.unlink()

        response_data = json.loads(
            self._post(DEVICE_CODE_URL, {'client_id': _client_id, 'scope': 'https://www.googleapis.com/auth/youtube'})
        )
        response_data['start_time'] = start_time
        response_data['expires'] = start_time + response_data['expires_in']
        _write_private(device_file, response_data)
        return DevicePrompt(url=response_data['verification_url'], code=response_data['user_code'])

    def reset_bearer_token(self) -> DevicePrompt:
        """Forget the pending device code and any cached token, then start a new device flow."""
        self.files.device.unlink(missing_ok=True)
        self.files.token.unlink(missing_ok=True)
        self.access_token = None
        self.refresh_token = None
        self.expires = None
        return self.request_bearer_token()

    def retrieve_bearer_token(self) -> None:
        """Exchange the pending device code for tokens.

        Raises AuthorizationPending or DeviceCodeRejected when Google does not grant them.
        """
        if not self.files.device.exists():
            raise DeviceCodeRejected('no pending device code')
        pending = json.loads(self.files.device.read_text(encoding='utf-8'))
        try:
            body = self._post(
                TOKEN_URL,
                {
                    'client_id': _client_id,
                    'client_secret': _client_secret,
                    'device_code': pending['device_code'],
                    'grant_type': 'urn:ietf:params:oauth:grant-type:device_code',
                },
            )
        except HTTPError as e:
            error = error_code(e)
            if error in _PENDING_ERRORS:
                raise AuthorizationPending(error) from e
            if error in _REJECTED_ERRORS:
                raise DeviceCodeRejected(error) from e
            raise
        response_data = json.loads(body)

        self.access_token = response_data['access_token']
        self.refresh_token = response_data['refresh_token']
        self.expires = pending['start_time'] + response_data['expires_in']
        self.cache_tokens()
        self.files.device.unlink()


@dataclass(frozen=True)
class SignInNeeded:
    """The user has no usable token: show them the device prompt."""

    prompt: DevicePrompt
    # The user had a token, and Google refused to refresh it: it expired or was revoked
    revoked: bool


def check_sign_in(files: TokenFiles, post: PostJson = post_json) -> SignInNeeded | None:
    """None when the user has a fresh token, refreshing it if needed; otherwise the prompt to sign in.

    Blocks on the network: call it in a worker thread.
    """
    innertube = OauthInnerTube(files, post=post)
    if innertube.has_bearer_token():
        return None
    return SignInNeeded(prompt=innertube.request_bearer_token(), revoked=innertube.revoked)


@dataclass(frozen=True)
class SignedOut:
    """The user has no usable token; no device code was requested."""

    # The user had a token, and it can never work again: Google refused to refresh it, or it was unreadable
    revoked: bool


def check_token(files: TokenFiles, post: PostJson = post_json) -> SignedOut | None:
    """None when the user has a fresh token, refreshing it if needed; otherwise SignedOut, without a new code.

    Blocks on the network: call it in a worker thread.
    """
    innertube = OauthInnerTube(files, post=post)
    if innertube.has_bearer_token():
        return None
    return SignedOut(revoked=innertube.revoked)


def request_code(files: TokenFiles, post: PostJson = post_json) -> DevicePrompt:
    """The prompt of the user's pending device code, requesting one if needed.

    Blocks on the network: call it in a worker thread.
    """
    return OauthInnerTube(files, post=post).request_bearer_token()


class Continued(Enum):
    GRANTED = 'granted'
    ALREADY_SIGNED_IN = 'already signed in'
    PENDING = 'pending'


@dataclass(frozen=True)
class NewCode:
    """The pending code can never be approved anymore; the user gets this one instead."""

    prompt: DevicePrompt


def continue_sign_in(files: TokenFiles, post: PostJson = post_json) -> Continued | NewCode:
    """What pressing Continue did: exchanged the approved code for a token, or why not.

    Blocks on the network: call it in a worker thread.
    """
    innertube = OauthInnerTube(files, post=post)
    if innertube.has_bearer_token():
        return Continued.ALREADY_SIGNED_IN
    try:
        innertube.retrieve_bearer_token()
    except AuthorizationPending:
        return Continued.PENDING
    except DeviceCodeRejected:
        return NewCode(prompt=innertube.reset_bearer_token())
    return Continued.GRANTED


def reset_sign_in(files: TokenFiles, post: PostJson = post_json) -> DevicePrompt:
    """Forget the user's token and pending code and start over with a new code.

    Blocks on the network: call it in a worker thread.
    """
    return OauthInnerTube(files, post=post).reset_bearer_token()
