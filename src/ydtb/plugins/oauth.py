import json
import os
import time
from collections.abc import Callable
from typing import Any
from urllib.error import HTTPError

from pytubefix import request
from pytubefix.innertube import InnerTube, _client_id, _client_secret

DEVICE_CODE_URL = 'https://oauth2.googleapis.com/device/code'
TOKEN_URL = 'https://oauth2.googleapis.com/token'

# Sends a JSON POST to a Google OAuth endpoint and returns the response body.
# Raises HTTPError when Google answers with an error status; its body is a JSON object with an `error` key
PostJson = Callable[[str, dict[str, str]], bytes]


class AuthorizationPending(Exception):
    """The user has not approved the device code yet."""


class DeviceCodeRejected(Exception):
    """The device code expired, is unknown, or the user denied access; a new code is needed."""


_PENDING_ERRORS = {'authorization_pending', 'slow_down'}
_REJECTED_ERRORS = {'expired_token', 'invalid_grant', 'access_denied'}


def post_json(url: str, data: dict[str, str]) -> bytes:
    response = request._execute_request(url, 'POST', headers={'Content-Type': 'application/json'}, data=data)
    body: bytes = response.read()
    return body


def _error_code(error: HTTPError) -> str | None:
    code: str | None = json.loads(error.read()).get('error')
    return code


class OauthInnerTube(InnerTube):  # type: ignore[misc]  # pytubefix ships no type hints
    access_token: str | None
    refresh_token: str | None
    # Epoch seconds
    expires: float | None

    def __init__(
        self,
        token_file: str,
        device_file: str,
        client: str = 'ANDROID_VR',
        use_oauth: bool = True,
        allow_cache: bool = True,
        post: PostJson = post_json,
    ) -> None:
        # Set before InnerTube.__init__, which refreshes a cached token through refresh_bearer_token
        self._post = post
        try:
            super().__init__(client, use_oauth, allow_cache, token_file)
        except HTTPError as e:
            # A revoked or expired refresh token can never be refreshed again:
            # drop the cached token so the device flow starts over
            if e.code != 400 or _error_code(e) != 'invalid_grant':
                raise
            os.unlink(token_file)
            super().__init__(client, use_oauth, allow_cache, token_file)
        self.device_file = device_file

    def has_bearer_token(self) -> bool:
        return bool(self.access_token)

    def refresh_bearer_token(self, force: bool = False) -> None:
        """Refresh the access token when it has expired; the same request as pytubefix's, sent through `post`."""
        if not self.use_oauth:
            return
        if self.expires is not None and self.expires > time.time() and not force:
            return
        if self.refresh_token is None:
            raise ValueError(f'{self.token_file} has an access token but no refresh token')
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

    def request_bearer_token(self) -> dict[str, str]:
        """Return the verification URL and user code of the pending device code, requesting one if needed."""
        # Subtracting 30 seconds is arbitrary to avoid potential time discrepancies
        start_time = int(time.time() - 30)
        if os.path.exists(self.device_file):
            with open(self.device_file, encoding='utf-8') as f:
                try:
                    pending: Any = json.load(f)
                except json.JSONDecodeError:
                    pending = None
            if isinstance(pending, dict) and pending.get('expires', 0) >= start_time:
                return {'url': pending['verification_url'], 'code': pending['user_code']}
            os.unlink(self.device_file)

        response_data = json.loads(
            self._post(DEVICE_CODE_URL, {'client_id': _client_id, 'scope': 'https://www.googleapis.com/auth/youtube'})
        )
        response_data['start_time'] = start_time
        response_data['expires'] = start_time + response_data['expires_in']
        os.makedirs(os.path.dirname(self.device_file) or '.', exist_ok=True)
        with open(self.device_file, 'w', encoding='utf-8') as f:
            json.dump(response_data, f)
        return {'url': response_data['verification_url'], 'code': response_data['user_code']}

    def reset_bearer_token(self) -> dict[str, str]:
        """Forget the pending device code and any cached token, then start a new device flow."""
        for path in (self.device_file, self.token_file):
            if os.path.exists(path):
                os.unlink(path)
        self.access_token = None
        self.refresh_token = None
        self.expires = None
        return self.request_bearer_token()

    def retrieve_bearer_token(self) -> bool:
        """Exchange the pending device code for tokens.

        Raises AuthorizationPending or DeviceCodeRejected when Google does not grant them.
        """
        if not os.path.exists(self.device_file):
            raise DeviceCodeRejected('no pending device code')
        with open(self.device_file, encoding='utf-8') as f:
            pending = json.load(f)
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
            error = _error_code(e)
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
        os.unlink(self.device_file)
        return True
