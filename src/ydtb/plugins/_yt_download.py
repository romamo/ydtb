import asyncio
import os
import ssl

from pyrogram import Client, filters
from pyrogram.errors import FloodWait, MessageIdInvalid, MessageNotModified
from pyrogram.types import ReplyParameters

# from youtubesearchpython import VideosSearch
from ydtb.config import Config
from ydtb.download_log import logged_download
from ydtb.plugins.streams import DOWNLOAD_SLOTS, Progress, download, open_video, select_stream

ssl._create_default_https_context = ssl._create_unverified_context  # type: ignore[assignment]

# @Client.on_inline_query()
# async def inlinequery(client, inline_query):
#     global search_yt
#     search_yt = inline_query.query
#     answer = []
#     video = VideosSearch(search_yt, limit=10).result()
#     yt_title = video["result"][0]["title"]
#     yt_views = video["result"][0]["viewCount"]["short"]
#     yt_duration = video["result"][0]["duration"]
#     yt_publish = video["result"][0]["publishedTime"]
#     yt_channel = video["result"][4]["channel"]["name"]
#     global yt_link
#     yt_link = video["result"][0]["link"]
#     if inline_query.query == "":
#         await inline_query.answer(
#             results=[
#                 InlineQueryResultArticle(
#                     title="Search any YouTube video...",
#                     input_message_content=InputTextMessageContent("Search Youtube Videos..."),
#                     description="Type to search!",
#                     reply_markup=InlineKeyboardMarkup(
#                         [
#                             [
#                                 InlineKeyboardButton("Search Videos...", switch_inline_query_current_chat="")
#                             ]
#                         ]
#                     )
#                 )
#             ]
#         )
#     elif inline_query.chat_type == inline_query.chat_type.BOT:
#         print(len(list(video)))
#         for i in range(len(list(video))):
#             answer.append(
#                 InlineQueryResultArticle(
#                     title=video["result"][i]["title"],
#                     thumb_url=video["result"][i]["thumbnails"][0]["url"],
#                     description=video["result"][i]["viewCount"]["short"],
#                     input_message_content=InputTextMessageContent(
#                         f"📝**Title:-** {yt_title}\n👁️‍🗨️**Views:-** {yt_views}\n⌛**Duration:-** {yt_duration}\n📅**Published:-** {yt_publish}\n📢**Published by:-** {yt_channel}\n📽️**Watch Video:-** <a href={yt_link}>Click here</a>"),
#                     reply_markup=InlineKeyboardMarkup(
#                         [
#                             [
#                                 InlineKeyboardButton("🎥Watch on YouTube", url=yt_link),
#                                 InlineKeyboardButton("🔍Search again", switch_inline_query_current_chat="")
#                             ],
#                             [
#                                 InlineKeyboardButton("📁Download", callback_data="link_down")
#                             ]
#                         ]
#                     ),
#                 )
#
#             ),
#     elif inline_query.chat_type != inline_query.chat_type.BOT:
#         for i in range(7):
#             answer.append(
#                 InlineQueryResultArticle(
#                     title=video["result"][0]["title"],
#                     thumb_url=video["result"][1]["thumbnails"][0]["url"],
#                     description=video["result"][0]["viewCount"]["short"],
#                     input_message_content=InputTextMessageContent(
#                         f"📝**Title:-** {yt_title}\n👁️‍🗨️**Views:-** {yt_views}\n⌛**Duration:-** {yt_duration}\n📅**Published:-** {yt_publish}\n📢**Published by:-** {yt_channel}\n📽️**Watch Video:-** <a href={yt_link}>Click here</a>"),
#                     reply_markup=InlineKeyboardMarkup(
#                         [
#                             [
#                                 InlineKeyboardButton("🎥Watch on YouTube", url=yt_link),
#                                 InlineKeyboardButton("🔍Search again", switch_inline_query_current_chat="")
#                             ]
#                         ]
#                     ),
#                 )
#
#             )
#     await inline_query.answer(
#         results=answer,
#         cache_time=1
#     )


# How often the download message is edited. Telegram throttles edits, so keep it slow.
PROGRESS_INTERVAL = 3


async def report_progress(message, label, progress):
    """Show the download progress until cancelled.

    The download runs in a worker thread and only writes counters, so the message is
    edited from here rather than from the callback.
    """
    shown = None
    while True:
        await asyncio.sleep(PROGRESS_INTERVAL)
        text = f"{label} {progress.fraction:.0%}"
        if text == shown:
            continue
        try:
            await message.edit_text(text)
        except FloodWait as e:
            # Telegram asks to back off; the next tick reports the percentage reached by then
            await asyncio.sleep(e.value)
        except MessageNotModified:
            shown = text
        except MessageIdInvalid:
            # The user deleted the message, so there is nothing left to report into
            return
        else:
            shown = text


yt_regex = r'(https?://)?(www\.)?(youtube|youtu|youtube-nocookie)\.(com|be)/(watch\?v=|embed/|v/|.+\?v=)?([^&=%\?]{11})'


@Client.on_callback_query(filters.regex("^oauth_(continue|reset)$"))
async def answer_old_sign_in_button(client, callback_query):
    # Sign-in prompts sent by earlier versions still carry Continue and Reset buttons; without an
    # answer a press would spin until Telegram gives up
    await callback_query.answer("No sign-in is needed anymore. Send the YouTube link again.", show_alert=True)


@Client.on_message(filters.regex(yt_regex))
async def yt_download(client: Client, message):
    reply = ReplyParameters(message_id=message.id)
    # Every download ends in one journal line with its outcome, whichever way it leaves; the line's
    # `error` and `frames` stand in for the traceback, whose message may hold a link or a title
    with logged_download() as outcome:
        try:
            await deliver_video(client, message, reply)
        except Exception as e:  # noqa: BLE001  # the handler's boundary: every failure is reported to the chat
            outcome.failed(e)
            await client.send_message(message.chat.id, f"Error occurred!!\n<i>{e}</i>", reply_parameters=reply)


async def deliver_video(client: Client, message, reply):
    """Download the video the message links to and send it back to the chat."""
    proxies = {"https": Config.PROXY} if Config.PROXY else None

    # dur = VideosSearch(youtube.watch_url, limit=1).result()
    # _duration = dur["result"][0]["duration"]
    # reply_markup = QUALITY_BUTTONS
    # await client.send_message(message.chat.id, f"Select your preferred format\n\nDuration: {str(_duration)}",
    #                        reply_markup=reply_markup)
    m = await client.send_message(message.chat.id, "Starting...", reply_parameters=reply)
    if m is None:
        raise RuntimeError("Telegram did not return the sent message")

    # Fetching the metadata and probing the formats waits on the network, just like the download
    youtube = await asyncio.to_thread(open_video, message.text, proxies)
    selection = await asyncio.to_thread(select_stream, youtube)
    # The title may come from a second request, so it is read off the loop too
    title = await asyncio.to_thread(lambda: youtube.title)
    stream = selection.video
    label = f"Downloading {stream.width}x{stream.height} {int(selection.filesize_mb)}M..."
    await m.edit_text(label)

    # if proxies:
    #     # Remove proxy while downloading
    #     proxy_support = request.ProxyHandler()
    #     opener = request.build_opener(proxy_support)
    #     request.install_opener(opener)

    progress = Progress(selection)
    youtube.register_on_progress_callback(progress.update)
    async with DOWNLOAD_SLOTS:
        reporter = asyncio.create_task(report_progress(m, label, progress))
        try:
            video = await asyncio.to_thread(download, selection, str(client.workdir), max_retries=10, timeout=300)
        finally:
            reporter.cancel()

    # m = await CallbackQuery.edit_message_text(
    #     "Downloading..."
    # )
    await m.edit_text("Sending ...")

    await client.send_video(
        message.chat.id, video, caption=title, reply_parameters=reply, width=stream.width, height=stream.height
    )
    os.remove(video)
    await m.delete()


# @Client.on_callback_query()
# async def callback_query(Client, CallbackQuery):
#     ## Download videos at the highest resolution
#     if CallbackQuery.data == "highest_res":
#         youtube = YouTube(link)
#         stream = youtube.streams.get_highest_resolution()
#         video = stream.download(output_path="downloads")
#         m = await CallbackQuery.edit_message_text(
#             "Downloading."
#         )
#         m.delete()
#         try:
#             await Client.send_video(chat_id, video, caption=youtube.title)
#             print("success")
#         except Exception as error:
#             await Client.send_message(chat_id, f"Error occurred:\n<i>{error}</i>")
#         os.remove(video)
#         await m.delete()
#     ## Download videos at the lowest resolution
#     elif CallbackQuery.data == "lowest_res":
#         youtube = YouTube(link)
#         stream = youtube.streams.get_lowest_resolution()
#         video = stream.download(output_path="downloads")
#         m = await CallbackQuery.edit_message_text(
#             "Downloading..."
#         )
#         try:
#             await Client.send_video(chat_id, video, caption=youtube.title)
#         except Exception as error:
#             await Client.send_message(chat_id, f"Error occurred!!\n<i>{error}</i>")
#         os.remove(video)
#         await m.delete()
#     ## Download audio
#     elif CallbackQuery.data == "audio":
#         youtube_audio = YouTube(link)
#         aud = youtube_audio.streams.get_audio_only().download(output_path="downloads")
#         m = await CallbackQuery.edit_message_text(
#             "Downloading..."
#         )
#         try:
#             await Client.send_audio(chat_id, aud, caption=youtube_audio.title, performer=youtube_audio.author, duration=youtube_audio.length)
#         except Exception as error:
#             await Client.send_message(chat_id, f"Something happened!\n<i>{error}</i>")
#         os.remove(aud)
#         await m.delete()
#     ## 720p
#     elif CallbackQuery.data == "720p":
#         youtube_720 = YouTube(link)
#         vid_720 = youtube_720.streams.get_by_resolution("720p").download("downloads")
#         m = await CallbackQuery.edit_message_text(
#             "Downloading..."
#         )
#         try:
#             await Client.send_video(chat_id, vid_720, caption=youtube_720.title)
#         except Exception as error:
#             await Client.send_message(chat_id, f"Error occurred!!\n<i>{error}</i>")
#         os.remove(vid_720)
#         await m.delete()
#     ## 360p
#     elif CallbackQuery.data == "360p":
#         youtube_360 = YouTube(link)
#         vid_360 = youtube_360.streams.get_by_resolution("360p").download("downloads")
#         m = await CallbackQuery.edit_message_text(
#             "Downloading..."
#         )
#         try:
#             await Client.send_video(chat_id, vid_360, caption=youtube_360.title)
#         except Exception as error:
#             await Client.send_message(chat_id, f"Error occurred!!\n<i>{error}</i>")
#         os.remove(vid_360)
#         await m.delete()
#     ## 480p
#     elif CallbackQuery.data == "480p":
#         youtube_480 = YouTube(link)
#         vid_480 = youtube_480.streams.get_lowest_resolution().download(output_path="downloads")
#         m = await CallbackQuery.edit_message_text(
#             "Downloading..."
#         )
#         try:
#             await Client.send_video(chat_id, vid_480, caption=youtube_480.title)
#         except Exception as error:
#             await Client.send_message(chat_id, f"Error occurred!!\n<i>{error}</i>")
#         os.remove(vid_480)
#         await m.delete()
#     ## Download video from a search result
#     elif CallbackQuery.data == "link_down":
#         youtube_down = YouTube(yt_link)
#         await CallbackQuery.edit_message_text(
#             f"File name:- {youtube_down.title}\n\n*Copy this link and send it directly(click this link to copy):- `{yt_link}`"
#         )
#
