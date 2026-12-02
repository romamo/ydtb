import asyncio
import os

from pyrogram import Client, filters
from pyrogram.errors.exceptions import MessageIdInvalid
from pytubefix import Playlist, Stream, YouTube

from ydtb.plugins.streams import ANONYMOUS_CLIENT, DOWNLOAD_SLOTS, download, select_stream


def audio_only(video: YouTube) -> Stream | None:
    """Fetch the formats of the video and pick its audio stream. Blocks on the network."""
    return video.streams.get_audio_only()


def playlist_folder(workdir: str | os.PathLike[str]) -> str:
    """Folder a playlist's files are downloaded into before they are sent: the bot's workdir, as for single videos."""
    return os.fspath(workdir)


PLAYLIST_REGEX = r'(.*)youtube.com/(.*)[&|?]list=(?P<playlist>[^&]*)(.*)'


@Client.on_message(filters.command("playlist_aud"))
async def playlist_aud(bot, message):
    link = message.text[12:]
    p_aud = Playlist(link, client=ANONYMOUS_CLIENT)
    chat_id = message.chat.id
    # len() walks every playlist page and caches the video URLs, so iterating `videos` below makes no requests
    lenth_of_playlist = str(await asyncio.to_thread(len, p_aud))
    m = await bot.send_message(
        message.chat.id, f"Downloading {p_aud.title} **(Audio)**\n\n0 completed of {lenth_of_playlist}"
    )
    for f, audio in enumerate(p_aud.videos, start=1):
        stream = await asyncio.to_thread(audio_only, audio)
        async with DOWNLOAD_SLOTS:
            PLAYLIST_AUD = await asyncio.to_thread(stream.download, output_path=playlist_folder(bot.workdir))
        try:
            await bot.send_audio(
                chat_id=chat_id,
                audio=PLAYLIST_AUD,
                caption=audio.title + ".mp3",
                file_name=audio.title + ".mp3",
                duration=audio.length,
                performer=audio.author,
            )
            os.remove(PLAYLIST_AUD)
        except Exception as error_aud:  # noqa: BLE001  # inherited from upstream: report and go on
            await bot.send_message(chat_id, f"Something happened!\n{error_aud}")
        try:
            if int(f) == int(lenth_of_playlist):
                await m.delete()
                await bot.send_message(
                    message.chat.id, f"Downloaded successfully! **(Audio)**\n\n{f!s} completed of {lenth_of_playlist}"
                )
            else:
                await m.edit_text(f"Downloading {p_aud.title}...\n\n{f!s} completed of {lenth_of_playlist}")
        except MessageIdInvalid:
            pass
    await m.delete()


@Client.on_message(filters.regex(PLAYLIST_REGEX))
async def playlist_down(bot, message):
    link = message.text
    p = Playlist(link, client=ANONYMOUS_CLIENT)
    chat_id = message.chat.id
    # len() walks every playlist page and caches the video URLs, so iterating `videos` below makes no requests
    length_of_playlist = str(await asyncio.to_thread(len, p))
    i = 0
    m = await bot.send_message(message.chat.id, f"Downloading {p.title}\n\n0 completed of {length_of_playlist}")
    for video in p.videos:
        selection = await asyncio.to_thread(select_stream, video)
        async with DOWNLOAD_SLOTS:
            PLAYLIST_VID = await asyncio.to_thread(download, selection, playlist_folder(bot.workdir))
        try:
            await bot.send_video(chat_id=chat_id, video=PLAYLIST_VID, caption=p.title)
            os.remove(PLAYLIST_VID)
        except Exception as ee:  # noqa: BLE001  # inherited from upstream: report and go on
            await bot.send_message(chat_id, f"Something happened!\n{ee}")
        i += 1
        try:
            if int(i) == int(length_of_playlist):
                await m.delete()
                await bot.send_message(
                    message.chat.id, f"Downloaded successfully!\n\n{i!s} completed of {length_of_playlist}"
                )
            else:
                await m.edit_text(f"Downloading {p.title}...\n\n{i!s} completed of {length_of_playlist}")
        except MessageIdInvalid:
            pass
    await m.delete()
