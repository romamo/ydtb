import asyncio
import os
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError
from urllib.request import urlopen

from imageio_ffmpeg import get_ffmpeg_exe
from pytubefix import Stream, StreamQuery, YouTube
from pytubefix.innertube import CLIENT_UNAVAILABLE_REASONS

from ydtb.plugins.oauth import SignInRequired, SignInRevoked, TokenFiles, is_revoked

# Downloads run in worker threads, so several can overlap; cap how many share the disk and the bandwidth
DOWNLOAD_SLOTS = asyncio.Semaphore(3)

# The client playlists are opened on, without a sign-in. ANDROID_VR stream URLs answer 403 past the
# first kilobytes without a poToken, and MWEB needs node to generate one
ANONYMOUS_CLIENT = 'VISION_OS'

# Resolution downloaded when YouTube serves it; otherwise the lowest served one is used
PREFERRED_RESOLUTION = '360p'

# Seconds to wait for YouTube to answer the probe of one format
PROBE_TIMEOUT = 30

# Characters dropped from a title before it names a file: path separators on any system, and NUL
PATH_SEPARATORS = str.maketrans('', '', '/\\\0')


class NoAvailableStream(Exception):
    pass


class SignedInClientRefused(Exception):
    """YouTube refused the signed-in TV client for this video; its reason is the message."""


@dataclass(frozen=True)
class Selection:
    video: Stream
    # None when the video stream is progressive and already carries audio
    audio: Stream | None

    @property
    def filesize(self) -> int:
        """Size of everything that will be downloaded; select_stream has already fetched it."""
        total: int = self.video.filesize
        if self.audio is not None:
            total += self.audio.filesize
        return total

    @property
    def filesize_mb(self) -> float:
        return self.filesize / 1024 / 1024


class Progress:
    """How much of a selection is downloaded.

    `update` is written by the download thread, `fraction` is read from the event loop.
    """

    def __init__(self, selection: Selection):
        self._total = selection.filesize
        self._done: dict[int, int] = {}

    def update(self, stream: Stream, chunk: bytes, bytes_remaining: int) -> None:
        """pytubefix progress callback, called for every chunk of every part."""
        self._done[stream.itag] = stream.filesize - bytes_remaining

    @property
    def fraction(self) -> float:
        return sum(self._done.values()) / self._total


def refuse_device_sign_in(verification_url: str, user_code: str) -> None:
    """pytubefix's OAuth verifier: the device sign-in runs in the chat, never on the bot's stdin."""
    raise SignInRequired('pytubefix asked for a device sign-in: the user has no usable token')


def open_video(
    url: str, files: TokenFiles, proxies: dict[str, str] | None, open_youtube: Callable[..., YouTube] = YouTube
) -> YouTube:
    """Fetch the player response on the user's OAuth token, which pytubefix sends from the TV client.

    There is no anonymous fallback: from a datacenter address YouTube refuses the anonymous client as a
    bot, and the user is told why the signed-in one was refused instead. pytubefix's own client fallback
    is disabled too, since it would send the token to IOS, which rejects it with 400. Unplayable answers
    pytubefix knows raise its own exceptions later, from `streams`; the two it cannot name raise
    SignedInClientRefused here with YouTube's reason. Blocks on the network: call it in a worker thread.
    """
    youtube = open_youtube(
        url,
        proxies=proxies,
        use_oauth=True,
        allow_oauth_cache=True,
        token_file=str(files.token),
        oauth_verifier=refuse_device_sign_in,
    )
    youtube.fallback_clients = []
    with dropped_when_refused(files):
        status = youtube.vid_info['playabilityStatus']
    reason = status.get('reason')
    if status['status'] == 'UNPLAYABLE' and reason in CLIENT_UNAVAILABLE_REASONS:
        raise SignedInClientRefused(f'YouTube refused this video to your signed-in account: {reason}')
    return youtube


@contextmanager
def dropped_when_refused(files: TokenFiles) -> Iterator[None]:
    """Drop the user's token and raise SignInRevoked when a request in the block refuses it.

    The token was revoked after the sign-in check, or Google refused pytubefix's own refresh of it:
    it can never work again, so it is dropped and the next link asks the user to sign in.
    """
    try:
        yield
    except HTTPError as e:
        if not is_revoked(e):
            raise
        files.token.unlink(missing_ok=True)
        raise SignInRevoked('Your YouTube sign-in has expired or was revoked. Send the link again to sign in.') from e


def is_available(stream: Stream) -> bool:
    """YouTube answers 403 for formats it refuses to serve; anything else is a real error.

    The probe is a GET of the first byte. `stream.filesize` is no probe: pytubefix fills it from the
    format's contentLength, and YouTube lists formats (such as itag 18 on TV) that answer 403 to every GET.
    """
    try:
        with urlopen(f"{stream.url}&range=0-0", timeout=PROBE_TIMEOUT) as response:
            response.read()
    except HTTPError as e:
        if e.code != 403:
            raise
        return False
    size: int = stream.filesize
    return size > 0


# Whether YouTube actually serves a stream
Probe = Callable[[Stream], bool]


def select_stream(youtube: YouTube, probe: Probe = is_available) -> Selection:
    """Fetch the formats of the video and pick one with select_from_streams. Blocks on the network."""
    return select_from_streams(youtube.streams, youtube.watch_url, probe)


def choose_stream(youtube: YouTube, files: TokenFiles, probe: Probe = is_available) -> tuple[Selection, str]:
    """Pick the stream as select_stream does and read the title, on a video open_video opened.

    The formats and the title are read on the user's token: pytubefix may refresh it there, rewriting
    the token file, or send it in a second request. So call this under the same lock as open_video; a
    refusal drops the token as there. The probes send no token. Blocks on the network: call it in a
    worker thread.
    """
    with dropped_when_refused(files):
        streams = youtube.streams
        title: str = youtube.title
    return select_from_streams(streams, youtube.watch_url, probe), title


def select_from_streams(streams: StreamQuery, watch_url: str, probe: Probe = is_available) -> Selection:
    """Pick PREFERRED_RESOLUTION when YouTube serves it, otherwise the lowest resolution it serves.

    Progressive streams are tried before H.264 video-only streams paired with an audio stream, which
    cost an ffmpeg merge: first at PREFERRED_RESOLUTION, then from the lowest resolution up.
    """
    progressive = list(streams.filter(progressive=True).order_by('resolution'))
    adaptive = [
        video
        for video in streams.filter(adaptive=True, only_video=True, mime_type='video/mp4').order_by('resolution')
        if video.video_codec.startswith('avc1')
    ]
    preferred = [video for video in progressive + adaptive if video.resolution == PREFERRED_RESOLUTION]
    rest = [video for video in progressive + adaptive if video.resolution != PREFERRED_RESOLUTION]

    # Probed on the first video-only candidate
    audio: Stream | None = None
    audio_probed = False
    for video in preferred + rest:
        if video.is_progressive:
            if probe(video):
                return Selection(video=video, audio=None)
            continue
        if not audio_probed:
            audio_probed = True
            audio = streams.get_audio_only()
            if audio is not None and not probe(audio):
                audio = None
        if audio is not None and probe(video):
            return Selection(video=video, audio=audio)
    raise NoAvailableStream(f"No downloadable stream for {watch_url}")


def safe_filename(stream: Stream) -> str:
    """The stream's default file name without path separators, so it names a file directly in its folder.

    The separators are dropped, as pytubefix's own download drops '/': a title such as 'a/b' or '/../a'
    would otherwise name a file in another folder. default_filename always ends with the extension,
    so the result is never empty, '.' or '..'.
    """
    name: str = stream.default_filename
    return name.translate(PATH_SEPARATORS)


def download(selection: Selection, output_path: str, **kwargs: Any) -> str:
    """Download the selection into output_path and return the path of a file with video and audio."""
    if selection.audio is None:
        path: str = selection.video.download(output_path=output_path, **kwargs)
        return path

    video_part = selection.video.download(output_path=output_path, filename_prefix='video_', **kwargs)
    audio_part = selection.audio.download(output_path=output_path, filename_prefix='audio_', **kwargs)
    target = os.path.join(output_path, safe_filename(selection.video))
    try:
        subprocess.run(
            [
                get_ffmpeg_exe(),
                '-y',
                '-loglevel',
                'error',
                '-i',
                video_part,
                '-i',
                audio_part,
                '-c',
                'copy',
                '-movflags',
                '+faststart',
                target,
            ],
            check=True,
        )
    finally:
        os.remove(video_part)
        os.remove(audio_part)
    return target
