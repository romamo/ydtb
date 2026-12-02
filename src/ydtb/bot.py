import logging
import os

from pyrogram import Client

from ydtb.config import Config

# Kurigram finds plugins by walking `root` as a folder relative to the current directory, which an installed
# package does not have, so the handler modules are listed and imported by their dotted names instead
PLUGINS = {
    "root": "ydtb.plugins",
    "include": ["_start", "_yt_download", "_yt_playlist", "help"],
}


class SkipUploadThrottle(logging.Filter):
    """Telegram throttles large uploads and Kurigram logs every wait it sits out.

    Waiting is the normal course of sending a video, so it is not worth a line in the journal.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        return "seconds before continuing" not in str(record.msg)


def configure_logging() -> None:
    """Write warnings of every library to stderr (the journal), and the bot's own lines from INFO on.

    Without a handler only Python's last resort wrote, from WARNING on, so the INFO line that ends a
    successful download never reached the journal. Kurigram's INFO chatter stays out.
    """
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("ydtb").setLevel(logging.INFO)
    logging.getLogger("pyrogram.session.session").addFilter(SkipUploadThrottle())


def main() -> None:
    configure_logging()
    # The session file lives in WORKDIR, and SQLite does not create its folder
    os.makedirs(Config.WORKDIR, exist_ok=True)
    bot = Client(
        "bot",
        api_id=Config.API_ID,
        api_hash=Config.API_HASH,
        bot_token=Config.BOT_TOKEN,
        plugins=PLUGINS,
        workdir=Config.WORKDIR,
    )
    bot.run()


if __name__ == "__main__":
    main()
