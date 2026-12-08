from pyrogram import Client, filters


def start_text(first_name: str) -> str:
    return (
        f"Hello {first_name}!\n\nThis bot downloads YouTube videos and playlists and sends them to you.\n\n"
        "●Send a link to a YouTube video :- to get it at 360p, or at the lowest resolution YouTube serves; "
        "the first time, sign in to your YouTube account\n"
        "●Send a link to a YouTube playlist :- to get every video of it\n"
        "●/playlist_aud - <i>link</i> :- to get the audio of every video of a playlist\n"
        "●/help :- for more info."
    )


@Client.on_message(filters.command("start") & filters.private)
async def start(bot, message):
    await message.reply(start_text(message.from_user.first_name))
