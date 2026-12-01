import logging

from pyrogram import Client

from config import Config


class SkipUploadThrottle(logging.Filter):
    """Telegram throttles large uploads and Kurigram logs every wait it sits out.

    Waiting is the normal course of sending a video, so it is not worth a line in the journal.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        return "seconds before continuing" not in str(record.msg)


logging.getLogger("pyrogram.session.session").addFilter(SkipUploadThrottle())

plugins = {"root": "plugins"}

bot = Client(
    "bot",
    api_id=Config.API_ID,
    api_hash=Config.API_HASH,
    bot_token=Config.BOT_TOKEN,
    plugins=plugins,
    workdir=Config.WORKDIR,
)
bot.run()
