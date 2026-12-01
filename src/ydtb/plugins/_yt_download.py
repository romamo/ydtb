import asyncio
import os
import ssl
import traceback

from pyrogram import Client, filters
from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait, MessageIdInvalid, MessageNotModified
from pyrogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReplyParameters,
)

# from youtubesearchpython import VideosSearch
from pytubefix import extract

from ydtb.config import Config
from ydtb.plugins.oauth import AuthorizationPending, DeviceCodeRejected, OauthInnerTube
from ydtb.plugins.streams import DOWNLOAD_SLOTS, Progress, download, open_video, select_stream

ssl._create_default_https_context = ssl._create_unverified_context  # type: ignore[assignment]

START_BUTTONS = InlineKeyboardMarkup([[InlineKeyboardButton("🔍Search YouTube", switch_inline_query_current_chat="")]])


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


QUALITY_BUTTONS = InlineKeyboardMarkup(
    [
        [
            InlineKeyboardButton("📽️High Quality", callback_data="highest_res"),
            InlineKeyboardButton("📽️720p", callback_data="720p"),
        ],
        [
            InlineKeyboardButton("📽️Low Quality", callback_data="lowest_res"),
            InlineKeyboardButton("📽️480p", callback_data="480p"),
        ],
        [InlineKeyboardButton("🎵Audio", callback_data="audio"), InlineKeyboardButton("📽️360p", callback_data="360p")],
    ]
)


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


# def default_oauth_verifier(bot, message, verification_url: str, user_code: str):
#     """ Default `print(...)` and `input(...)` for oauth verification """
#     print(f'Please open {verification_url} and input code {user_code}')
#     loop = asyncio.get_running_loop()
#
#     async def update_message():
#         await bot.send_message(message.chat.id, f"ASK")
#
#     asyncio.run_coroutine_threadsafe(update_message(), loop)
#
#     # input('Press enter when you have completed this step.')


def get_tokens(message):
    token_file = f"data/tokens/{message.chat.id}.json"
    device_file = f"data/tokens/d{message.chat.id}.json"
    return token_file, device_file


message_cache: dict[int, Message] = {}

OAUTH_BUTTONS = InlineKeyboardMarkup(
    [
        [
            InlineKeyboardButton("Continue", callback_data="oauth_continue"),
            InlineKeyboardButton("Reset to start again", callback_data="oauth_reset"),
        ]
    ]
)


def oauth_prompt(response):
    return f"""Please connect a device to continue
1. Open {response['url']}
2. Enter the code: <code>{response['code']}</code>
3. Choose your account
4. Click <b>Allow YouTube on TV</b> to access your Google Account
5. Return to bot and click <b>Continue</b> to continue downloading"""


@Client.on_callback_query(filters.regex("^oauth_continue$"))
async def handle_continue_button(client, callback_query):
    token_file, device_file = get_tokens(callback_query.message)
    innertube = OauthInnerTube(use_oauth=True, token_file=token_file, device_file=device_file)
    if innertube.has_bearer_token():
        # Continue pressed again after access was already granted
        await callback_query.answer("Already connected. Send a YouTube link to download.", show_alert=True)
        return
    try:
        granted = innertube.retrieve_bearer_token()
    except AuthorizationPending:
        await callback_query.answer(
            "Access is not approved yet. Finish steps 1-4 first, then press Continue again.", show_alert=True
        )
        return
    except DeviceCodeRejected:
        # The code can never be approved anymore: show a fresh one in place
        response = innertube.reset_bearer_token()
        await callback_query.answer("This code is no longer valid. Use the new code in the message.", show_alert=True)
        await callback_query.message.edit_text(
            oauth_prompt(response), parse_mode=ParseMode.HTML, reply_markup=OAUTH_BUTTONS
        )
        return

    # Acknowledge the callback to let Telegram know the interaction was handled
    await callback_query.answer("Processing your request...")
    if granted:
        # Your logic when "Continue" is pressed
        await callback_query.message.edit_text("Access granted. Continue downloading...")
        if message_cache.get(callback_query.message.chat.id) and extract.video_id(
            message_cache[callback_query.message.chat.id].text
        ):
            await yt_download(client, message_cache[callback_query.message.chat.id])
        else:
            await client.send_message(callback_query.message.chat.id, "Please send a YouTube link to start downloading")


@Client.on_callback_query(filters.regex("^oauth_reset$"))
async def handle_reset_button(client, callback_query):
    await callback_query.answer("Starting again...")

    token_file, device_file = get_tokens(callback_query.message)
    innertube = OauthInnerTube(use_oauth=True, token_file=token_file, device_file=device_file)
    # message_cache is kept, so Continue still resumes the link that started the flow
    response = innertube.reset_bearer_token()
    await callback_query.message.edit_text(
        oauth_prompt(response), parse_mode=ParseMode.HTML, reply_markup=OAUTH_BUTTONS
    )


@Client.on_message(filters.regex(yt_regex))
async def yt_download(client: Client, message):
    # global chat_id
    # chat_id = message.chat.id
    # global link

    reply = ReplyParameters(message_id=message.id)
    try:
        proxies = {"https": Config.PROXY} if Config.PROXY else None

        token_file, device_file = get_tokens(message)

        innertube = OauthInnerTube(use_oauth=True, token_file=token_file, device_file=device_file)
        if not innertube.has_bearer_token():
            response = innertube.request_bearer_token()
            if isinstance(response, dict):
                # Save temporarily message.text
                message_cache[message.chat.id] = message
                await client.send_message(
                    message.chat.id, oauth_prompt(response), parse_mode=ParseMode.HTML, reply_markup=OAUTH_BUTTONS
                )
                return
            innertube.fetch_bearer_token()

        # dur = VideosSearch(youtube.watch_url, limit=1).result()
        # _duration = dur["result"][0]["duration"]
        # reply_markup = QUALITY_BUTTONS
        # await client.send_message(message.chat.id, f"Select your preferred format\n\nDuration: {str(_duration)}",
        #                        reply_markup=reply_markup)
        m = await client.send_message(message.chat.id, "Starting...", reply_parameters=reply)
        if m is None:
            raise RuntimeError("Telegram did not return the sent message")

        # Fetching the metadata and probing the formats waits on the network, just like the download
        youtube = await asyncio.to_thread(open_video, message.text, token_file, proxies)
        selection = await asyncio.to_thread(select_stream, youtube)
        # With OAuth the title comes from a second request to the `next` endpoint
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
    except Exception as e:  # noqa: BLE001  # the handler's boundary: every failure is reported to the chat
        traceback.print_exception(e)
        await client.send_message(message.chat.id, f"Error occurred!!\n<i>{e}</i>", reply_parameters=reply)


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
