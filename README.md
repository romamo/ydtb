# ydtb

A minimalist Telegram bot that downloads YouTube videos and playlists and sends them back to the chat. Each user signs in to their own YouTube account once, and every video they ask for is fetched on that account.

## Run it

You need a bot token from [@BotFather](https://t.me/BotFather) and an API ID and hash from [my.telegram.org/apps](https://my.telegram.org/apps). The bot reads them from the environment:

| Variable | Meaning |
|---|---|
| `API_ID` | Telegram API ID |
| `API_HASH` | Telegram API hash |
| `BOT_TOKEN` | the bot's token |
| `WORKDIR` | where the Telegram session, users' YouTube tokens and the videos being sent are kept (default `./data`) |
| `PROXY` | optional HTTPS proxy URL for YouTube, such as `http://host:port`; credentials go before the host as in any proxy URL |

The Telegram session is written to `data/` under the working directory, and each user's YouTube token to `data/tokens/<telegram user id>.json`, readable only by the bot's OS user. Keep that folder between runs and private: a token gives access to its owner's YouTube account. Versions before 0.3.0 named a token by chat: a private chat's token is its user's and is used again, while a group's is never read and may be deleted (its name starts with `-`).

### With Docker

```bash
docker run -d --name ydtb --restart unless-stopped \
  -e API_ID -e API_HASH -e BOT_TOKEN \
  -v ydtb-data:/srv/ydtb/data \
  ghcr.io/romamo/ydtb:latest
```

### With uv

Install a [release](https://github.com/romamo/ydtb/releases) as a command (needs [uv](https://docs.astral.sh/uv/) and git), then run it:

```bash
uv tool install --python 3.14 git+https://github.com/romamo/ydtb@vX.Y.Z
ydtb
```

To run it as a service, see [systemd/README.md](systemd/README.md).

## Use it

- Send a YouTube link: the bot sends the video (360p when YouTube serves it). The first time, it asks you to sign in: open the link it shows, enter its code, choose your account, allow YouTube on TV, then press **Continue** and the bot downloads the link. **Reset** gives a new code. The sign-in happens in a private chat with the bot, never in a group, where anyone could enter the code first; once signed in, your links work in groups too. If your sign-in expires or YouTube refuses your account, the bot tells you why
- Send a playlist link: the bot sends every video of the playlist
- `/playlist_aud <link>`: the bot sends every video of the playlist as audio

## Logs

The bot writes its log to stderr (the journal under systemd or Docker), one JSON object per line. The keys below are a contract: a log collector may read them to report production failures, so changing a key or an event is a breaking change. The `start` and `download` events name no chat, user, link, video or title, no line logged with an exception carries the exception's text, and no frame gives an absolute path. A library's own `message` is written as the library wrote it, so a collector reads only the events.

Every line has:

| Key | Value |
|---|---|
| `ts` | the time in UTC, ISO 8601 with milliseconds, such as `2026-12-02T09:17:00.123Z` |
| `level` | `INFO`, `WARNING`, `ERROR`, ... |
| `logger` | the logger's name, such as `ydtb.download` or `pyrogram.session.session` |

A line the bot writes as an event adds `event` and its fields; any other line adds `message`. A line logged with an exception adds `error`, the exception's qualified class (`module.Class`), and `frames`, its traceback outermost first, each frame `{"file", "line", "function"}` with `file` relative to the `sys.path` entry holding it (`ydtb/plugins/streams.py`), or the module's name for a file under none.

| Event | Logger | Fields |
|---|---|---|
| `start` | `ydtb.bot` | `versions`: the installed `ydtb`, `pytubefix`, `kurigram` and `python` versions |
| `download` | `ydtb.download` | `outcome`: `ok` (level `INFO`) or `failed` (level `ERROR`, with `error` and `frames`); `peak_rss_mb`: the process's peak memory in whole MiB |

Every single-video download ends in exactly one `download` line; a link answered with the sign-in prompt downloads nothing and writes none. A failure of the sign-in itself is a `message` line on `ydtb.sign_in` with `error` and `frames`; no line holds a token or a code:

```json
{"ts": "2026-12-02T09:17:00.123Z", "level": "ERROR", "logger": "ydtb.download", "event": "download", "outcome": "failed", "peak_rss_mb": 112, "error": "pytubefix.exceptions.VideoUnavailable", "frames": [{"file": "ydtb/plugins/_yt_download.py", "line": 142, "function": "yt_download"}]}
```

The bot's own loggers (`ydtb.*`) write from INFO on, every library from WARNING on; Kurigram's wait between the parts of a large upload is left out.

## Develop

```bash
uv sync --frozen
uv run pytest
uv run ruff format --check . && uv run ruff check . && uv run mypy
uv run ydtb
```

Where the project is heading is in [docs/product.md](docs/product.md). Releases are cut by [shipmill](https://github.com/shipmill/shipmill): each pull request adds its changelog entry to `changelog.d/`.

## License

GNU General Public License v3.0, see [LICENSE](LICENSE).

## Credits

- [YouTube-bot-telegram](https://github.com/sanila2007/YouTube_bot_telegram) by [Sanila Ranatunga](https://github.com/sanila2007), which this bot is forked from
