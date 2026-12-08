import io
import json
import time
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError

import pytest

from ydtb.plugins.oauth import (
    DEVICE_CODE_URL,
    TOKEN_URL,
    AuthorizationPending,
    Continued,
    DeviceCodeRejected,
    DevicePrompt,
    NewCode,
    OauthInnerTube,
    SignInNeeded,
    TokenFiles,
    check_sign_in,
    continue_sign_in,
    reset_sign_in,
)

DEVICE_CODE = {
    'device_code': 'device-1',
    'user_code': 'ABCD-EFGH',
    'verification_url': 'https://www.google.com/device',
    'expires_in': 1800,
    'interval': 5,
}


def google_error(status: int, error: str) -> HTTPError:
    body = io.BytesIO(json.dumps({'error': error}).encode())
    return HTTPError(TOKEN_URL, status, error, Message(), body)


class FakeGoogle:
    """Answers OAuth requests in order: a dict is a JSON body, an HTTPError is raised."""

    def __init__(self, *answers: dict[str, object] | HTTPError) -> None:
        self.answers = list(answers)
        self.requests: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, data: dict[str, str]) -> bytes:
        self.requests.append((url, data))
        answer = self.answers.pop(0)
        if isinstance(answer, HTTPError):
            raise answer
        return json.dumps(answer).encode()


PROMPT = DevicePrompt(url='https://www.google.com/device', code='ABCD-EFGH')


@pytest.fixture
def files(tmp_path: Path) -> TokenFiles:
    return TokenFiles.of(tmp_path, 42)


@pytest.fixture
def token_file(files: TokenFiles) -> Path:
    return files.token


@pytest.fixture
def device_file(files: TokenFiles) -> Path:
    return files.device


def make(token_file: Path, device_file: Path, google: FakeGoogle) -> OauthInnerTube:
    return OauthInnerTube(TokenFiles(token=token_file, device=device_file), post=google)


def cache_token(token_file: Path, expires: float) -> None:
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(
        json.dumps(
            {
                'access_token': 'access-old',
                'refresh_token': 'refresh-1',
                'expires': expires,
                'visitorData': None,
                'po_token': None,
            }
        )
    )


def write_pending(device_file: Path, expires: float) -> None:
    device_file.parent.mkdir(parents=True, exist_ok=True)
    device_file.write_text(json.dumps({**DEVICE_CODE, 'start_time': int(time.time()) - 60, 'expires': expires}))


def test_without_cached_token_there_is_no_bearer_token(token_file: Path, device_file: Path) -> None:
    google = FakeGoogle()

    innertube = make(token_file, device_file, google)

    assert not innertube.has_bearer_token()
    assert google.requests == []


def test_request_bearer_token_asks_google_once_and_reuses_the_pending_code(token_file: Path, device_file: Path) -> None:
    google = FakeGoogle(DEVICE_CODE)
    innertube = make(token_file, device_file, google)

    first = innertube.request_bearer_token()
    second = innertube.request_bearer_token()

    assert first == second == PROMPT
    assert [url for url, _ in google.requests] == [DEVICE_CODE_URL]
    assert json.loads(device_file.read_text())['device_code'] == 'device-1'


def test_request_bearer_token_replaces_an_expired_pending_code(token_file: Path, device_file: Path) -> None:
    write_pending(device_file, expires=time.time() - 3600)
    google = FakeGoogle({**DEVICE_CODE, 'device_code': 'device-2', 'user_code': 'NEW-CODE'})

    response = make(token_file, device_file, google).request_bearer_token()

    assert response.code == 'NEW-CODE'
    assert json.loads(device_file.read_text())['device_code'] == 'device-2'


def test_request_bearer_token_replaces_a_corrupt_pending_code(token_file: Path, device_file: Path) -> None:
    device_file.parent.mkdir(parents=True)
    device_file.write_text('{not json')
    google = FakeGoogle(DEVICE_CODE)

    response = make(token_file, device_file, google).request_bearer_token()

    assert response.code == DEVICE_CODE['user_code']
    assert len(google.requests) == 1


@pytest.mark.parametrize('error', ['authorization_pending', 'slow_down'])
def test_retrieve_before_approval_is_pending_and_keeps_the_code(
    token_file: Path, device_file: Path, error: str
) -> None:
    write_pending(device_file, expires=time.time() + 600)
    innertube = make(token_file, device_file, FakeGoogle(google_error(428, error)))

    with pytest.raises(AuthorizationPending):
        innertube.retrieve_bearer_token()

    assert device_file.exists()
    assert not token_file.exists()


@pytest.mark.parametrize('error', ['expired_token', 'invalid_grant', 'access_denied'])
def test_retrieve_with_a_dead_code_is_rejected(token_file: Path, device_file: Path, error: str) -> None:
    write_pending(device_file, expires=time.time() + 600)
    innertube = make(token_file, device_file, FakeGoogle(google_error(400, error)))

    with pytest.raises(DeviceCodeRejected):
        innertube.retrieve_bearer_token()

    assert not token_file.exists()


def test_retrieve_without_a_pending_code_is_rejected_without_asking_google(token_file: Path, device_file: Path) -> None:
    google = FakeGoogle()

    with pytest.raises(DeviceCodeRejected):
        make(token_file, device_file, google).retrieve_bearer_token()

    assert google.requests == []


def test_retrieve_passes_a_google_error_page_that_is_not_json_through(token_file: Path, device_file: Path) -> None:
    write_pending(device_file, expires=time.time() + 600)
    page = HTTPError(TOKEN_URL, 502, 'Bad Gateway', Message(), io.BytesIO(b'<html>502</html>'))

    with pytest.raises(HTTPError) as raised:
        make(token_file, device_file, FakeGoogle(page)).retrieve_bearer_token()

    assert raised.value.code == 502


def test_retrieve_passes_unknown_google_errors_through(token_file: Path, device_file: Path) -> None:
    write_pending(device_file, expires=time.time() + 600)
    innertube = make(token_file, device_file, FakeGoogle(google_error(401, 'invalid_client')))

    with pytest.raises(HTTPError) as raised:
        innertube.retrieve_bearer_token()

    assert raised.value.code == 401


def test_retrieve_after_approval_caches_the_tokens_and_drops_the_code(token_file: Path, device_file: Path) -> None:
    write_pending(device_file, expires=time.time() + 600)
    google = FakeGoogle({'access_token': 'access-1', 'refresh_token': 'refresh-1', 'expires_in': 3600})
    innertube = make(token_file, device_file, google)

    innertube.retrieve_bearer_token()

    assert innertube.has_bearer_token()
    assert not device_file.exists()
    cached = json.loads(token_file.read_text())
    assert (cached['access_token'], cached['refresh_token']) == ('access-1', 'refresh-1')
    assert google.requests[0][1]['device_code'] == 'device-1'
    # A new instance, as each handler creates, picks the cached token up without asking Google
    assert make(token_file, device_file, FakeGoogle()).has_bearer_token()


def test_a_cached_token_that_expired_is_refreshed(token_file: Path, device_file: Path) -> None:
    cache_token(token_file, expires=time.time() - 60)
    google = FakeGoogle({'access_token': 'access-new', 'expires_in': 3600})

    innertube = make(token_file, device_file, google)

    assert innertube.access_token == 'access-new'
    assert google.requests[0][0] == TOKEN_URL
    assert google.requests[0][1]['refresh_token'] == 'refresh-1'
    assert json.loads(token_file.read_text())['access_token'] == 'access-new'


def test_a_revoked_refresh_token_drops_the_cache_so_the_device_flow_starts_over(
    token_file: Path, device_file: Path
) -> None:
    cache_token(token_file, expires=time.time() - 60)

    innertube = make(token_file, device_file, FakeGoogle(google_error(400, 'invalid_grant')))

    assert not innertube.has_bearer_token()
    assert innertube.revoked
    assert not token_file.exists()


def test_other_refresh_errors_are_not_mistaken_for_a_revoked_token(token_file: Path, device_file: Path) -> None:
    cache_token(token_file, expires=time.time() - 60)

    with pytest.raises(HTTPError):
        make(token_file, device_file, FakeGoogle(google_error(400, 'invalid_client')))

    assert token_file.exists()


def test_reset_forgets_the_token_and_the_code_and_issues_a_new_code(token_file: Path, device_file: Path) -> None:
    cache_token(token_file, expires=time.time() + 3600)
    write_pending(device_file, expires=time.time() + 600)
    google = FakeGoogle({**DEVICE_CODE, 'device_code': 'device-2', 'user_code': 'NEW-CODE'})
    innertube = make(token_file, device_file, google)

    response = innertube.reset_bearer_token()

    assert response.code == 'NEW-CODE'
    assert not innertube.has_bearer_token()
    assert not token_file.exists()
    assert json.loads(device_file.read_text())['device_code'] == 'device-2'


def test_a_fresh_cached_token_is_not_revoked(token_file: Path, device_file: Path) -> None:
    cache_token(token_file, expires=time.time() + 3600)

    innertube = make(token_file, device_file, FakeGoogle())

    assert innertube.has_bearer_token()
    assert not innertube.revoked


# Q-5: one user's token is not readable by another user


def test_each_telegram_user_has_files_of_their_own(tmp_path: Path) -> None:
    first, second = TokenFiles.of(tmp_path, 1001), TokenFiles.of(tmp_path, 1002)

    assert first.token != second.token
    assert first.device != second.device
    assert {first.token.parent, second.token.parent} == {tmp_path / 'tokens'}


def test_one_users_token_does_not_sign_in_another(tmp_path: Path) -> None:
    signed_in = TokenFiles.of(tmp_path, 1001)
    cache_token(signed_in.token, expires=time.time() + 3600)

    assert check_sign_in(signed_in, post=FakeGoogle()) is None
    other = check_sign_in(TokenFiles.of(tmp_path, 1002), post=FakeGoogle(DEVICE_CODE))
    assert other == SignInNeeded(prompt=PROMPT, revoked=False)


@pytest.mark.parametrize('user_id', [0, -5, True])
def test_a_token_file_needs_a_telegram_user_id(tmp_path: Path, user_id: int) -> None:
    with pytest.raises(ValueError):
        TokenFiles.of(tmp_path, user_id)


def test_tokens_and_codes_are_readable_by_the_bots_user_alone(files: TokenFiles) -> None:
    files.token.parent.mkdir(mode=0o755)
    google = FakeGoogle(DEVICE_CODE, {'access_token': 'access-1', 'refresh_token': 'refresh-1', 'expires_in': 3600})
    innertube = OauthInnerTube(files, post=google)

    innertube.request_bearer_token()
    assert files.device.stat().st_mode & 0o777 == 0o600
    innertube.retrieve_bearer_token()

    assert files.token.parent.stat().st_mode & 0o777 == 0o700
    assert files.token.stat().st_mode & 0o777 == 0o600


# What the chat's buttons do


def test_a_user_without_a_token_is_asked_to_sign_in(files: TokenFiles) -> None:
    assert check_sign_in(files, post=FakeGoogle(DEVICE_CODE)) == SignInNeeded(prompt=PROMPT, revoked=False)


def test_a_user_whose_token_was_revoked_is_told_so(files: TokenFiles) -> None:
    cache_token(files.token, expires=time.time() - 60)

    needed = check_sign_in(files, post=FakeGoogle(google_error(400, 'invalid_grant'), DEVICE_CODE))

    assert needed == SignInNeeded(prompt=PROMPT, revoked=True)


def test_continue_after_approval_signs_the_user_in(files: TokenFiles) -> None:
    write_pending(files.device, expires=time.time() + 600)
    google = FakeGoogle({'access_token': 'access-1', 'refresh_token': 'refresh-1', 'expires_in': 3600})

    assert continue_sign_in(files, post=google) is Continued.GRANTED
    assert check_sign_in(files, post=FakeGoogle()) is None


def test_continue_before_approval_is_pending(files: TokenFiles) -> None:
    write_pending(files.device, expires=time.time() + 600)

    assert continue_sign_in(files, post=FakeGoogle(google_error(428, 'authorization_pending'))) is Continued.PENDING


def test_continue_with_a_dead_code_gives_a_new_one(files: TokenFiles) -> None:
    write_pending(files.device, expires=time.time() + 600)
    google = FakeGoogle(google_error(400, 'expired_token'), {**DEVICE_CODE, 'user_code': 'NEW-CODE'})

    result = continue_sign_in(files, post=google)

    assert isinstance(result, NewCode)
    assert result.prompt.code == 'NEW-CODE'


def test_continue_when_already_signed_in_asks_google_nothing(files: TokenFiles) -> None:
    cache_token(files.token, expires=time.time() + 3600)
    google = FakeGoogle()

    assert continue_sign_in(files, post=google) is Continued.ALREADY_SIGNED_IN
    assert google.requests == []


def test_reset_signs_the_user_out_and_shows_a_new_code(files: TokenFiles) -> None:
    cache_token(files.token, expires=time.time() + 3600)

    prompt = reset_sign_in(files, post=FakeGoogle({**DEVICE_CODE, 'user_code': 'NEW-CODE'}))

    assert prompt.code == 'NEW-CODE'
    assert not files.token.exists()


# A token file cut short (a crash mid-write on an older version, a full disk) or of another shape
UNREADABLE_TOKENS = [
    b'{"access_tok',
    b'\xff\xfe',
    b'[]',
    b'{"refresh_token": "refresh-1"}',
    b'{"access_token": "access-old", "refresh_token": "refresh-1", "expires": "soon"}',
]


@pytest.mark.parametrize('content', UNREADABLE_TOKENS)
def test_an_unreadable_token_file_reads_as_a_revoked_sign_in(files: TokenFiles, content: bytes) -> None:
    files.make_folder()
    files.token.write_bytes(content)

    needed = check_sign_in(files, post=FakeGoogle(DEVICE_CODE))

    assert needed == SignInNeeded(prompt=PROMPT, revoked=True)
    assert not files.token.exists()


@pytest.mark.parametrize('content', UNREADABLE_TOKENS)
def test_reset_works_on_an_unreadable_token_file(files: TokenFiles, content: bytes) -> None:
    files.make_folder()
    files.token.write_bytes(content)

    prompt = reset_sign_in(files, post=FakeGoogle({**DEVICE_CODE, 'user_code': 'NEW-CODE'}))

    assert prompt.code == 'NEW-CODE'
    assert not files.token.exists()
