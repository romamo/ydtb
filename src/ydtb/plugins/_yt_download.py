import asyncio
import html
import logging
import os
import ssl
from collections.abc import Callable

from pyrogram import Client, filters
from pyrogram.enums import ChatType, ParseMode
from pyrogram.errors import FloodWait, MessageIdInvalid, MessageNotModified
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, ReplyParameters
from pytubefix import YouTube

# from youtubesearchpython import VideosSearch
from ydtb.config import Config
from ydtb.download_log import logged_download
from ydtb.plugins.oauth import (
    SIGN_IN_LOGGER_NAME,
    Continued,
    DevicePrompt,
    NewCode,
    PostJson,
    TokenFiles,
    check_token,
    continue_sign_in,
    post_json,
    request_code,
    reset_sign_in,
)
from ydtb.plugins.streams import DOWNLOAD_SLOTS, Progress, choose_stream, download, open_video

# Failures of the sign-in itself, outside any download. The line carries the error class and frames,
# never the exception's text, so no token or code reaches the journal
SIGN_IN_LOGGER = logging.getLogger(SIGN_IN_LOGGER_NAME)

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


# The link that started each user's sign-in, by Telegram user id, so Continue can download it.
# Kept in memory only: after a restart the user sends the link again
pending_links: dict[int, Message] = {}

# One sign-in step at a time per user: two presses of Continue, or two links sent at once, would
# otherwise race on the user's token file and pending code
sign_in_locks: dict[int, asyncio.Lock] = {}


def user_lock(user_id: int) -> asyncio.Lock:
    return sign_in_locks.setdefault(user_id, asyncio.Lock())


NO_USER = (
    "Downloads need a sign-in to your own YouTube account, and this message has no Telegram user to sign in. "
    "Send the link from your own account."
)
NOT_YOUR_SIGN_IN = "This sign-in belongs to another user. Send a YouTube link to start your own."
OLD_PROMPT = "This sign-in prompt is from an earlier version of the bot. Send the YouTube link again."
SIGN_IN_FAILED = "Could not check your YouTube sign-in. Try again in a minute.\n<i>{error}</i>"
PRIVATE_ONLY = (
    "Downloads need a sign-in to your own YouTube account. Its code must not be shown in a group, where "
    "anyone could enter it first: send me the link in a private chat to sign in, then links work here too."
)
REVOKED = "Your Google sign-in has expired or was revoked, so the bot can no longer use it. Sign in again.\n\n"


def sign_in_buttons(user_id: int) -> InlineKeyboardMarkup:
    """Continue and Reset for one user's sign-in; the user id in the data keeps other users' presses out."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Continue", callback_data=f"oauth_continue:{user_id}"),
                InlineKeyboardButton("Reset to start again", callback_data=f"oauth_reset:{user_id}"),
            ]
        ]
    )


def oauth_prompt(prompt: DevicePrompt) -> str:
    return f"""Please sign in to YouTube to download
1. Open {prompt.url}
2. Enter the code: <code>{prompt.code}</code>
3. Choose your account
4. Click <b>Allow YouTube on TV</b> to access your Google Account
5. Return to the bot and click <b>Continue</b> to continue downloading"""


def token_files(client: Client, user_id: int) -> TokenFiles:
    return TokenFiles.of(str(client.workdir), user_id)


@Client.on_callback_query(filters.regex("^oauth_(continue|reset)$"))
async def answer_old_sign_in_button(client: Client, callback_query: CallbackQuery) -> None:
    # Prompts sent by earlier versions carry buttons without a user id; without an answer a press
    # would spin until Telegram gives up
    await callback_query.answer(OLD_PROMPT, show_alert=True)


def pressed_by_owner(callback_query) -> bool:
    """Whether the user who pressed the button is the one whose sign-in it belongs to."""
    owner = int(callback_query.data.split(":", 1)[1])
    return callback_query.from_user is not None and callback_query.from_user.id == owner


@Client.on_callback_query(filters.regex(r"^oauth_continue:\d+$"))
async def handle_continue_button(client, callback_query):
    await continue_pressed(client, callback_query)


async def continue_pressed(client, callback_query, post: PostJson = post_json):
    if not pressed_by_owner(callback_query):
        await callback_query.answer(NOT_YOUR_SIGN_IN, show_alert=True)
        return
    user_id = callback_query.from_user.id
    try:
        async with user_lock(user_id):
            result = await asyncio.to_thread(continue_sign_in, token_files(client, user_id), post)
    except Exception as e:  # the handler's boundary: the user is told, the journal gets the class
        SIGN_IN_LOGGER.error("sign-in failed", exc_info=e)
        await callback_query.answer("Could not reach Google. Press Continue again in a minute.", show_alert=True)
        return

    if result is Continued.ALREADY_SIGNED_IN:
        await callback_query.answer("You are already signed in. Send a YouTube link to download.", show_alert=True)
        return
    if result is Continued.PENDING:
        await callback_query.answer(
            "Google has not approved the code yet. Finish steps 1-4 first, then press Continue again.",
            show_alert=True,
        )
        return
    if isinstance(result, NewCode):
        # The code expired or was denied, so it can never be approved: show a fresh one in place
        await callback_query.answer(
            "This code has expired or was denied. Use the new code in the message.", show_alert=True
        )
        await callback_query.message.edit_text(
            oauth_prompt(result.prompt), parse_mode=ParseMode.HTML, reply_markup=sign_in_buttons(user_id)
        )
        return

    await callback_query.answer("Signed in.")
    link = pending_links.pop(user_id, None)
    if link is None:
        await callback_query.message.edit_text("Signed in. Send a YouTube link to download.")
        return
    await callback_query.message.edit_text("Signed in. Downloading your link...")
    await yt_download(client, link)


@Client.on_callback_query(filters.regex(r"^oauth_reset:\d+$"))
async def handle_reset_button(client, callback_query):
    await reset_pressed(client, callback_query)


async def reset_pressed(client, callback_query, post: PostJson = post_json):
    if not pressed_by_owner(callback_query):
        await callback_query.answer(NOT_YOUR_SIGN_IN, show_alert=True)
        return
    user_id = callback_query.from_user.id
    try:
        # pending_links is kept, so Continue still downloads the link that started the sign-in
        async with user_lock(user_id):
            prompt = await asyncio.to_thread(reset_sign_in, token_files(client, user_id), post)
    except Exception as e:  # the handler's boundary: the user is told, the journal gets the class
        SIGN_IN_LOGGER.error("sign-in failed", exc_info=e)
        await callback_query.answer("Could not reach Google. Press Reset again in a minute.", show_alert=True)
        return
    await callback_query.answer("Starting again...")
    await callback_query.message.edit_text(
        oauth_prompt(prompt), parse_mode=ParseMode.HTML, reply_markup=sign_in_buttons(user_id)
    )


async def signed_in(client: Client, message, reply, post: PostJson = post_json) -> TokenFiles | None:
    """The user's token files when they are signed in; otherwise the user is shown why and how to sign in.

    A device code is only requested in a private chat, the one place it is shown.
    """
    if message.from_user is None:
        await client.send_message(message.chat.id, NO_USER, reply_parameters=reply)
        return None
    user_id = message.from_user.id
    files = token_files(client, user_id)
    prompt: DevicePrompt | None = None
    try:
        async with user_lock(user_id):
            signed_out = await asyncio.to_thread(check_token, files, post)
            if signed_out is not None and message.chat.type == ChatType.PRIVATE:
                prompt = await asyncio.to_thread(request_code, files, post)
    except Exception as e:  # the handler's boundary: the user is told, the journal gets the class
        SIGN_IN_LOGGER.error("sign-in check failed", exc_info=e)
        await client.send_message(
            message.chat.id,
            SIGN_IN_FAILED.format(error=html.escape(str(e))),
            parse_mode=ParseMode.HTML,
            reply_parameters=reply,
        )
        return None
    if signed_out is None:
        return files
    # A token dropped as revoked or unreadable is told wherever the link was sent
    revoked = REVOKED if signed_out.revoked else ""
    if prompt is None:
        # Outside a private chat no code was requested: anyone could enter it first
        await client.send_message(message.chat.id, revoked + PRIVATE_ONLY, reply_parameters=reply)
        return None
    pending_links[user_id] = message
    text = revoked + oauth_prompt(prompt)
    await client.send_message(
        message.chat.id,
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=sign_in_buttons(user_id),
        reply_parameters=reply,
    )
    return None


@Client.on_message(filters.regex(yt_regex))
async def yt_download(client: Client, message):
    reply = ReplyParameters(message_id=message.id)
    # A sign-in prompt downloads nothing, so it writes no download event
    files = await signed_in(client, message, reply)
    if files is None:
        return
    # Every download ends in one journal line with its outcome, whichever way it leaves; the line's
    # `error` and `frames` stand in for the traceback, whose message may hold a link or a title
    with logged_download() as outcome:
        try:
            await deliver_video(client, message, reply, files, user_lock(message.from_user.id))
        except Exception as e:  # noqa: BLE001  # the handler's boundary: every failure is reported to the chat
            outcome.failed(e)
            await client.send_message(message.chat.id, f"Error occurred!!\n<i>{e}</i>", reply_parameters=reply)


async def deliver_video(
    client: Client,
    message,
    reply,
    files: TokenFiles,
    lock: asyncio.Lock,
    open_youtube: Callable[..., YouTube] = YouTube,
):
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

    # Fetching the metadata and probing the formats waits on the network, just like the download.
    # pytubefix may refresh the token, rewriting its file, while it opens the video, reads its formats
    # or its title (which may take a second request), so no sign-in step of this user runs meanwhile.
    # The download itself sends no token and runs after the lock is released
    async with lock:
        youtube = await asyncio.to_thread(open_video, message.text, files, proxies, open_youtube)
        selection, title = await asyncio.to_thread(choose_stream, youtube, files)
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
