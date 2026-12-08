import io
import re
import subprocess
import threading
from collections.abc import Iterator
from email.message import Message as Headers
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, ClassVar
from urllib.error import HTTPError

import pytest
from imageio_ffmpeg import get_ffmpeg_exe
from pytubefix import Stream, StreamQuery
from pytubefix.monostate import Monostate

from ydtb.plugins.oauth import SignInRequired, SignInRevoked, TokenFiles
from ydtb.plugins.streams import (
    NoAvailableStream,
    Selection,
    SignedInClientRefused,
    choose_stream,
    download,
    is_available,
    open_video,
    refuse_device_sign_in,
    select_from_streams,
)

WATCH_URL = 'https://www.youtube.com/watch?v=test'


class OpenedVideo:
    """Stands in for pytubefix's YouTube: records how it was built and whether the player response was fetched."""

    # The playability status YouTube answers; each test sets its own
    status: ClassVar[dict[str, Any]] = {'status': 'OK'}
    opened: ClassVar[list['OpenedVideo']] = []

    def __init__(self, url: str, **kwargs: Any) -> None:
        self.url = url
        self.kwargs = kwargs
        self.fallback_clients = ['TV', 'IOS']
        self.fetched = False
        self.opened.append(self)

    @property
    def vid_info(self) -> dict[str, Any]:
        self.fetched = True
        return {'playabilityStatus': self.status}


def opener(status: dict[str, Any]) -> type[OpenedVideo]:
    class Opened(OpenedVideo):
        pass

    Opened.status = status
    Opened.opened = []
    return Opened


def test_a_video_is_opened_on_the_users_token_without_any_fallback(tmp_path: Path) -> None:
    proxies = {'https': 'http://proxy.invalid:3128'}
    files = TokenFiles.of(tmp_path, 1001)
    opened = opener({'status': 'OK'})

    youtube = open_video(WATCH_URL, files, proxies, open_youtube=opened)

    assert isinstance(youtube, OpenedVideo)
    assert youtube.url == WATCH_URL
    assert youtube.kwargs == {
        'proxies': proxies,
        'use_oauth': True,
        'allow_oauth_cache': True,
        'token_file': str(files.token),
        'oauth_verifier': refuse_device_sign_in,
    }
    assert youtube.fallback_clients == []
    # The player response is fetched here, in the caller's worker thread
    assert youtube.fetched


@pytest.mark.parametrize('reason', ['The page needs to be reloaded.', 'This video is not available'])
def test_a_refused_signed_in_client_names_youtubes_reason_and_is_not_retried_anonymously(
    tmp_path: Path, reason: str
) -> None:
    opened = opener({'status': 'UNPLAYABLE', 'reason': reason})

    with pytest.raises(SignedInClientRefused) as raised:
        open_video(WATCH_URL, TokenFiles.of(tmp_path, 1001), None, open_youtube=opened)

    assert reason in str(raised.value)
    assert len(opened.opened) == 1


def test_other_unplayable_answers_are_left_to_pytubefix(tmp_path: Path) -> None:
    # pytubefix raises its own, more precise exception for these once the streams are read
    status = {'status': 'LOGIN_REQUIRED', 'reason': 'Sign in to confirm your age'}

    youtube = open_video(WATCH_URL, TokenFiles.of(tmp_path, 1001), None, open_youtube=opener(status))

    assert isinstance(youtube, OpenedVideo)


def refusing(error: HTTPError) -> type[OpenedVideo]:
    class Refused(OpenedVideo):
        @property
        def vid_info(self) -> dict[str, Any]:
            raise error

    return Refused


def http_error(status: int, body: bytes) -> HTTPError:
    return HTTPError('https://oauth2.googleapis.com/token', status, 'refused', Headers(), io.BytesIO(body))


@pytest.mark.parametrize(
    'error',
    [
        http_error(401, b'{"error": {"code": 401}}'),
        http_error(400, b'{"error": "invalid_grant"}'),
    ],
)
def test_a_token_refused_while_opening_is_dropped_and_the_user_told(tmp_path: Path, error: HTTPError) -> None:
    files = TokenFiles.of(tmp_path, 1001)
    files.make_folder()
    files.token.write_text('{}', encoding='utf-8')

    with pytest.raises(SignInRevoked, match='Send the link again to sign in'):
        open_video(WATCH_URL, files, None, open_youtube=refusing(error))

    assert not files.token.exists()


@pytest.mark.parametrize('body', [b'<html>Server Error</html>', b'{"error": "backend_error"}'])
def test_other_http_errors_while_opening_keep_the_token(tmp_path: Path, body: bytes) -> None:
    files = TokenFiles.of(tmp_path, 1001)
    files.make_folder()
    files.token.write_text('{}', encoding='utf-8')

    with pytest.raises(HTTPError):
        open_video(WATCH_URL, files, None, open_youtube=refusing(http_error(400 if b'{' in body else 500, body)))

    assert files.token.exists()


def test_pytubefix_never_waits_on_stdin_for_a_sign_in() -> None:
    with pytest.raises(SignInRequired):
        refuse_device_sign_in('https://www.google.com/device', 'ABCD-EFGH')


# itag: (mimeType, width, height); the resolution of each itag comes from pytubefix's own table
FORMATS = {
    18: ('video/mp4; codecs="avc1.42001E, mp4a.40.2"', 640, 360),  # progressive 360p
    22: ('video/mp4; codecs="avc1.64001F, mp4a.40.2"', 1280, 720),  # progressive 720p
    160: ('video/mp4; codecs="avc1.4d400c"', 256, 144),  # video-only 144p
    133: ('video/mp4; codecs="avc1.4d4015"', 426, 240),  # video-only 240p
    134: ('video/mp4; codecs="avc1.4d401e"', 640, 360),  # video-only 360p
    395: ('video/mp4; codecs="av01.0.00M.08"', 426, 240),  # video-only 240p AV1, which is not downloaded
    140: ('audio/mp4; codecs="mp4a.40.2"', None, None),  # audio-only
}


def format_data(
    itag: int, url: str = 'https://example.invalid/videoplayback?itag=0', size: int = 1000
) -> dict[str, Any]:
    mime_type, width, height = FORMATS[itag]
    data: dict[str, Any] = {
        'url': url,
        'itag': itag,
        'mimeType': mime_type,
        'is_otf': False,
        'bitrate': 100_000,
        'contentLength': str(size),
        'approxDurationMs': '1000',
        'lastModified': '0',
    }
    if width is not None:
        data.update(width=width, height=height, fps=30)
    return data


def monostate(title: str = 'Clip') -> Monostate:
    return Monostate(on_progress=None, on_complete=None, title=title)


def make_streams(*itags: int) -> StreamQuery:
    shared = monostate()
    return StreamQuery([Stream(format_data(itag), shared, '', '') for itag in itags])


class Probe:
    """Serves the given itags and refuses every other one, recording the order of the probes."""

    def __init__(self, *served: int) -> None:
        self.served = set(served)
        self.probed: list[int] = []

    def __call__(self, stream: Stream) -> bool:
        self.probed.append(stream.itag)
        return stream.itag in self.served


def chosen(selection: Selection) -> tuple[int, int | None]:
    return selection.video.itag, None if selection.audio is None else selection.audio.itag


ALL = (18, 22, 160, 133, 134, 395, 140)


def test_preferred_progressive_stream_is_taken_without_probing_others() -> None:
    probe = Probe(*ALL)

    selection = select_from_streams(make_streams(*ALL), WATCH_URL, probe)

    assert chosen(selection) == (18, None)
    assert probe.probed == [18]


def test_preferred_resolution_falls_back_to_video_only_plus_audio() -> None:
    probe = Probe(22, 160, 133, 134, 140)

    selection = select_from_streams(make_streams(*ALL), WATCH_URL, probe)

    assert chosen(selection) == (134, 140)
    assert probe.probed == [18, 140, 134]


def test_without_preferred_resolution_progressive_streams_come_first() -> None:
    probe = Probe(22, 160, 133, 140)

    selection = select_from_streams(make_streams(*ALL), WATCH_URL, probe)

    assert chosen(selection) == (22, None)
    assert probe.probed == [18, 140, 134, 22]


def test_without_progressive_streams_the_lowest_video_only_resolution_wins() -> None:
    probe = Probe(160, 133, 140)

    selection = select_from_streams(make_streams(*ALL), WATCH_URL, probe)

    assert chosen(selection) == (160, 140)
    assert probe.probed == [18, 140, 134, 22, 160]


def test_video_only_streams_other_than_h264_are_never_tried() -> None:
    probe = Probe(395, 140)

    with pytest.raises(NoAvailableStream, match=re.escape(WATCH_URL)):
        select_from_streams(make_streams(395, 140), WATCH_URL, probe)

    assert probe.probed == []


def test_refused_audio_rules_out_every_video_only_stream_and_is_probed_once() -> None:
    probe = Probe(160, 133, 134)

    with pytest.raises(NoAvailableStream):
        select_from_streams(make_streams(160, 133, 134, 140), WATCH_URL, probe)

    assert probe.probed == [140]


class ListedVideo:
    """An opened video whose formats and title pytubefix reads afterwards, on the user's token.

    `refused_at` names the attribute whose read fails with `error`, as pytubefix's refresh of an
    expired token or its `next` request for the title fails.
    """

    watch_url = WATCH_URL

    def __init__(self, refused_at: str | None = None, error: HTTPError | None = None) -> None:
        self.refused_at = refused_at
        self.error = error

    def _read(self, name: str) -> None:
        if self.refused_at == name and self.error is not None:
            raise self.error

    @property
    def streams(self) -> StreamQuery:
        self._read('streams')
        return make_streams(18, 140)

    @property
    def title(self) -> str:
        self._read('title')
        return 'Clip'


def signed_in_files(tmp_path: Path) -> TokenFiles:
    files = TokenFiles.of(tmp_path, 1001)
    files.make_folder()
    files.token.write_text('{}', encoding='utf-8')
    return files


def test_the_stream_and_the_title_are_chosen_on_an_opened_video(tmp_path: Path) -> None:
    files = signed_in_files(tmp_path)

    selection, title = choose_stream(ListedVideo(), files, Probe(18))

    assert chosen(selection) == (18, None)
    assert title == 'Clip'
    assert files.token.exists()


@pytest.mark.parametrize('refused_at', ['streams', 'title'])
# Status and body, so each case builds its own error: reading an error's body consumes it
@pytest.mark.parametrize('status, body', [(401, b'{"error": {"code": 401}}'), (400, b'{"error": "invalid_grant"}')])
def test_a_token_refused_after_opening_is_dropped_and_the_user_told(
    tmp_path: Path, refused_at: str, status: int, body: bytes
) -> None:
    files = signed_in_files(tmp_path)

    with pytest.raises(SignInRevoked, match='Send the link again to sign in'):
        choose_stream(ListedVideo(refused_at, http_error(status, body)), files, Probe(18))

    assert not files.token.exists()


@pytest.mark.parametrize('refused_at', ['streams', 'title'])
def test_other_http_errors_after_opening_keep_the_token(tmp_path: Path, refused_at: str) -> None:
    files = signed_in_files(tmp_path)

    with pytest.raises(HTTPError):
        choose_stream(ListedVideo(refused_at, http_error(500, b'<html>Server Error</html>')), files, Probe(18))

    assert files.token.exists()


class StatusHandler(BaseHTTPRequestHandler):
    """Answers every GET with the status code given as the URL path, like /403."""

    def do_GET(self) -> None:
        status = int(self.path.split('?')[0].strip('/'))
        self.send_response(status)
        self.send_header('Content-Length', '1')
        self.end_headers()
        self.wfile.write(b'x')

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture(scope='module')
def server() -> Iterator[str]:
    httpd = HTTPServer(('127.0.0.1', 0), StatusHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{httpd.server_port}'
    httpd.shutdown()
    thread.join()


def stream_at(url: str) -> Stream:
    return Stream(format_data(18, url=f'{url}?itag=18'), monostate(), '', '')


def test_probe_accepts_a_served_stream(server: str) -> None:
    assert is_available(stream_at(f'{server}/206'))


def test_probe_refuses_a_stream_answered_with_403(server: str) -> None:
    assert not is_available(stream_at(f'{server}/403'))


def test_probe_raises_on_other_errors(server: str) -> None:
    with pytest.raises(HTTPError) as raised:
        is_available(stream_at(f'{server}/500'))
    assert raised.value.code == 500


FFMPEG_SOURCES = {
    'video': ['-f', 'lavfi', '-i', 'testsrc=size=64x64:rate=10:duration=1', '-c:v', 'mpeg4'],
    'audio': ['-f', 'lavfi', '-i', 'sine=duration=1', '-c:a', 'aac'],
}


class GeneratedStream(Stream):  # type: ignore[misc]  # pytubefix ships no type hints
    """A stream whose download renders a short clip with ffmpeg instead of fetching it from YouTube."""

    def __init__(self, itag: int, kind: str | None, title: str = 'Clip') -> None:
        super().__init__(format_data(itag), monostate(title), '', '')
        self.kind = kind
        self.downloads: list[str] = []

    def download(self, output_path: str, filename_prefix: str = '', **kwargs: Any) -> str:
        # Named the way pytubefix's own download names the file
        path: str = self.get_file_path(output_path=output_path, filename_prefix=filename_prefix, file_system='ext4')
        if self.kind is None:
            Path(path).write_bytes(b'not a media file')
        else:
            subprocess.run([get_ffmpeg_exe(), '-y', '-loglevel', 'error', *FFMPEG_SOURCES[self.kind], path], check=True)
        self.downloads.append(path)
        return path


def media_streams(path: str) -> list[str]:
    """Kinds of the streams in a media file, as ffmpeg reports them."""
    probe = subprocess.run([get_ffmpeg_exe(), '-hide_banner', '-i', path], check=False, capture_output=True, text=True)
    return [kind for kind in ('Video', 'Audio') if f': {kind}:' in probe.stderr]


def test_download_of_a_progressive_stream_is_the_stream_file(tmp_path: Path) -> None:
    video = GeneratedStream(18, 'video')

    path = download(Selection(video=video, audio=None), str(tmp_path), max_retries=10)

    assert path == video.downloads[0]
    assert [p.name for p in tmp_path.iterdir()] == ['Clip.mp4']


def test_download_merges_video_and_audio_parts_into_one_file(tmp_path: Path) -> None:
    selection = Selection(video=GeneratedStream(134, 'video'), audio=GeneratedStream(140, 'audio'))

    path = download(selection, str(tmp_path))

    assert path == str(tmp_path / 'Clip.mp4')
    assert media_streams(path) == ['Video', 'Audio']
    assert [p.name for p in tmp_path.iterdir()] == ['Clip.mp4']


@pytest.mark.parametrize('title', ['Earn 10K/Month', '/../Escape', 'Back\\slash'])
def test_merged_file_stays_directly_in_the_output_path_whatever_the_title(tmp_path: Path, title: str) -> None:
    selection = Selection(video=GeneratedStream(134, 'video', title), audio=GeneratedStream(140, 'audio', title))

    path = Path(download(selection, str(tmp_path)))

    assert path.parent == tmp_path
    assert '/' not in path.name and '\\' not in path.name
    assert media_streams(str(path)) == ['Video', 'Audio']
    assert [p.name for p in tmp_path.iterdir()] == [path.name]


def test_download_removes_the_parts_when_the_merge_fails(tmp_path: Path) -> None:
    selection = Selection(video=GeneratedStream(134, 'video'), audio=GeneratedStream(140, None))

    with pytest.raises(subprocess.CalledProcessError):
        download(selection, str(tmp_path))

    assert list(tmp_path.iterdir()) == []
