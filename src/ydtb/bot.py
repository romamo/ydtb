import logging
import os
import platform
from importlib.metadata import version
from typing import TextIO

from pyrogram import Client

from ydtb.config import Config
from ydtb.download_log import JsonFormatter, event

LOGGER = logging.getLogger("ydtb.bot")
# The distributions whose versions the start event names, besides Python's
VERSIONED = ("ydtb", "pytubefix", "kurigram")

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


def configure_logging(stream: TextIO | None = None) -> logging.Handler:
    """Write warnings of every library to `stream` (stderr, the journal), and the bot's own lines from INFO on.

    Each line is one JSON object (`JsonFormatter`). Without a handler only Python's last resort wrote,
    from WARNING on, so the INFO line that ends a successful download never reached the journal.
    Kurigram's INFO chatter stays out. Returns the handler it installed on the root logger.
    """
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SkipUploadThrottle())
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    logging.getLogger("ydtb").setLevel(logging.INFO)
    return handler


def log_start() -> None:
    """Write the start event, which names the versions a failure report quotes."""
    versions = {name: version(name) for name in VERSIONED}
    versions["python"] = platform.python_version()
    LOGGER.info("start", extra=event("start", versions=versions))


def main() -> None:
    configure_logging()
    log_start()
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
