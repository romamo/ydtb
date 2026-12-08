from pyrogram import Client, filters

HELP_TEXT = (
    "This bot downloads YouTube videos and playlists and sends them to you.\n\n"
    "◉ Download a video - <i>send a link to a YouTube video; it comes at 360p, "
    "or at the lowest resolution YouTube serves. The first time, the bot asks you to sign in to YouTube</i>\n"
    "◉ Download the videos of a playlist - <i>send a link to a YouTube playlist</i>\n"
    "◉ Download the audio of every video of a playlist\n"
    "     /playlist_aud - link of the playlist"
)


@Client.on_message(filters.command("help") & filters.private)
async def help(bot, message):
    await message.reply(HELP_TEXT)
