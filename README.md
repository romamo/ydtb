# ydtb

A minimalist Telegram bot that downloads YouTube videos and playlists and sends them back to the chat. Nobody has to sign in: a link is answered with the video.

## Run it

You need a bot token from [@BotFather](https://t.me/BotFather) and an API ID and hash from [my.telegram.org/apps](https://my.telegram.org/apps). The bot reads them from the environment:

| Variable | Meaning |
|---|---|
| `API_ID` | Telegram API ID |
| `API_HASH` | Telegram API hash |
| `BOT_TOKEN` | the bot's token |
| `WORKDIR` | where the Telegram session and the videos being sent are kept (default `./data`) |
| `PROXY` | optional HTTPS proxy URL for YouTube, such as `http://host:port`; credentials go before the host as in any proxy URL |

The Telegram session is written to `data/` under the working directory, so keep that folder between runs and private. Earlier versions also kept users' YouTube tokens in `data/tokens/`; nothing reads them anymore, so that folder may be deleted.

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

- Send a YouTube link: the bot sends the video (360p when YouTube serves it)
- Send a playlist link: the bot sends every video of the playlist
- `/playlist_aud <link>`: the bot sends every video of the playlist as audio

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
