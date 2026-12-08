# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Telegram bot (Kurigram, a maintained Pyrogram fork imported as `pyrogram`) that downloads YouTube videos and playlists via `pytubefix` and sends them back to the chat. Fork of `sanila2007/YouTube_bot_telegram`. Users never sign in: every video is fetched anonymously. Packaged as `ydtb` (`src/ydtb/`), released by shipmill as a git tag and a GHCR image. Where it is heading is in `docs/product.md`.

## Commands

```bash
uv sync --frozen            # install dependencies, dev tools included (uv.lock is the source of truth)
uv run ydtb                 # run the bot (needs API_ID, API_HASH, BOT_TOKEN in the environment)
uv run pytest               # tests in tests/; no network, no Telegram
uv run ruff format --check . && uv run ruff check . && uv run mypy   # the other CI checks
uv run test_download.py     # manual smoke script: anonymous download of a hardcoded URL, no Telegram involved
```

`test_download.py` is a standalone script, not a pytest test: pytest only collects `tests/`, and ruff skips the script. mypy checks every module, strictly only `bot.py`, `download_log.py`, `plugins/streams.py` and `tests/` (the handlers inherited from upstream are not annotated); new modules should join the strict list. Tests replace the network through parameters (`probe=` in `select_from_streams`, `open_youtube=` in `open_video`) or test subclasses, never by monkeypatching.

Paths below are relative to `src/ydtb/`. Environment variables are read in `config.py`: `API_ID`, `API_HASH`, `BOT_TOKEN` (required), `WORKDIR` (default `./data`), `PROXY` (optional HTTPS proxy passed to pytubefix). Nothing loads `.env` automatically; export the variables, pass them to `docker run`, or let systemd's `EnvironmentFile` do it.

Python 3.14 is required (`pyproject.toml`, CI and the `Dockerfile`). The original `pyrogram` package is unmaintained and fails to import on 3.14, which is why the bot depends on `kurigram`; do not add `pyrogram` back. Dependencies are managed in `pyproject.toml` + `uv.lock`. `pytubefix` is pinned to a commit of the `romamo/pytubefix` fork (branch `players-4478f82b-05692067-b485e332`) that solves the signature and `n` of YouTube's TCL player variant (`player_ias_tcl`, served to VISION_OS), which since December 2026 has no standalone signature function: the fork finds the function that builds a stream URL and runs it in pytubefix's Node runner (`nodejs-wheel-binaries`, already a pytubefix dependency), as yt-dlp does (#39, #40). Upstream has no such fix yet (PyPI 11.4.0 still raises `RegexMatchError` on these players), so stay on the fork until a PyPI release solves them.

## Architecture

`bot.main()` (the `ydtb` command) creates a single Pyrogram `Client` with `plugins=PLUGINS`. Kurigram imports the modules listed in `PLUGINS["include"]` from `ydtb.plugins` and registers their `@Client.on_message` / `@Client.on_callback_query` handlers. Kurigram's default, walking `root` as a folder relative to the cwd, does not work for an installed package, so a new handler module must be added to that list; `tests/test_package.py` fails when one is missing. The session file (`bot.session`) and downloaded videos live in `Config.WORKDIR`.

### Single video flow (`plugins/_yt_download.py`)

1. `yt_download` fires on any message matching `yt_regex` and runs `deliver_video` inside `logged_download()` from `download_log.py`, which ends every download, successful or failed, in exactly one `download` event on the `ydtb.download` logger: `"outcome": "ok"` (INFO) or `"outcome": "failed"` (ERROR) with `error` (the exception's `module.Class`) and `frames`, plus `peak_rss_mb`. A failure caught at the handler's boundary is passed to `outcome.failed(e)` and reported to the chat; no raw traceback is printed, since its message may hold a link or a title, and the event's `frames` take its place. An exception escaping the boundary counts as a failure too. The line carries the exception's class and frames, never its message, and no chat id, user, link, video id or title (`docs/product.md` Q-7, spec 001): keep it that way. `bot.configure_logging()` installs `JsonFormatter` from `download_log.py` on stderr, so every record, a library's too, is one JSON object per line (`ts`, `level`, `logger`, then `event` and its fields via `extra=event(...)`, or `message`; `error` and `frames` for a record with exception information, never its text). The README documents the keys as a contract: changing one goes through the design gate. It lets the `ydtb` loggers through from INFO while other libraries stay at WARNING, and `bot.main()` writes the `start` event with the installed versions
2. `open_video` from `plugins/streams.py` fetches the player response without OAuth on `ANONYMOUS_CLIENT` (VISION_OS: ANDROID_VR URLs return 403 past the first kilobytes without a poToken), with pytubefix's client fallback disabled. Users are never asked to sign in: pytubefix forces the TV client for OAuth, and since October 2026 YouTube answers TV with "The page needs to be reloaded.", so a sign-in would change nothing. Earlier versions ran Google's device-code flow and kept tokens in `data/tokens/`; that folder is no longer read or written. `answer_old_sign_in_button` answers the **Continue** and **Reset** buttons of prompts those versions left in chats (callbacks `oauth_continue`, `oauth_reset`) with an alert to send the link again
3. The stream is chosen by `select_stream` and fetched by `download` from `plugins/streams.py`, written to `client.workdir`, sent with `send_video`, then deleted

Every blocking part of the download path (metadata fetch, format probing, the download and the `ffmpeg` merge) runs in a worker thread via `asyncio.to_thread`, so the bot keeps serving other chats while a video downloads, and `DOWNLOAD_SLOTS` in `plugins/streams.py` caps how many downloads run at once. Progress follows the same split: pytubefix calls `Progress.update` in the worker thread, which only writes a per-stream byte counter, while `report_progress` runs as a task on the loop, edits the message every `PROGRESS_INTERVAL` seconds and is cancelled when the download ends. Keep new network or download calls off the loop the same way; note that `youtube.streams` and `playlist.videos` fetch on attribute access, so they belong inside the threaded call, not in front of it.

Large parts of this file are commented out (inline search via `youtubesearchpython`, quality selection buttons). `/help` (`HELP_TEXT` in `plugins/help.py`) and `/start` (`start_text` in `plugins/_start.py`) list only what works, and `tests/test_texts.py` keeps search and quality selection out of them.

### Stream selection (`plugins/streams.py`)

YouTube intermittently answers 403 for individual formats (in September 2026 the progressive itag 18 was rejected on every client for a while, then served again). `select_stream` fetches the formats and hands them to `select_from_streams`, which probes candidates with a one-byte GET (the listed `contentLength` says nothing about whether a format is served; in November 2026 TV listed itag 18 but answered 403 to every request for it) and returns `PREFERRED_RESOLUTION` (360p) when it is actually served, otherwise the lowest resolution that is: progressive streams first, then H.264 video-only streams paired with an audio stream. `download` merges the two parts with `ffmpeg -c copy`, using the binary bundled in the `imageio-ffmpeg` dependency, so no system `ffmpeg` is needed.

### Playlists (`plugins/_yt_playlist.py`)

`/playlist_aud <link>` and any message matching `PLAYLIST_REGEX` download sequentially into `client.workdir` (the folder `playlist_folder` returns), deleting each file once sent. This path does not use the proxy. A playlist URL containing `watch?v=` can match both the playlist and the single-video handlers.

## CI and releases

`.github/workflows/ci.yml` runs on GitHub-hosted runners for every pull request and push to `main`: ruff format, ruff lint, mypy and pytest (`checks`), then `package`, which builds the wheel, imports every handler module from it outside the checkout, and builds the Docker image. shipmill's release workflow calls it with `ref` to check a release commit.

Releases follow `.github/shipmill.toml` (start in `dry-run`): the `stable` lane releases `main` after every batch of merges, its version bumped from the CHANGELOG headings, and `hotfix` releases from `release/X.Y` by hand. Each pull request adds its entry as a file in `changelog.d/` instead of editing `CHANGELOG.md`. A stable or hotfix release tags `vX.Y.Z`, opens a GitHub release and dispatches `.github/workflows/publish.yml`, which pushes `ghcr.io/romamo/ydtb:X.Y.Z` and `:latest` for linux/amd64 and linux/arm64. `uv tool install git+https://github.com/romamo/ydtb@vX.Y.Z` installs a release directly.

This repository deploys nothing. Owners deploy a release from their own infrastructure; `systemd/` is a generic example. Agent sessions triage, fix and land here through the shipmill gate (`[agents]` and `[autonomy]` in the policy). Production incidents come in only anonymised (`docs/product.md` Q-7): an error class and a minimal reproduction, never chat ids, user names, users' video titles or host details.

## Notes

- `data/` holds the Pyrogram session (and, on servers that ran versions before 0.3.0, unused token files) and is gitignored as a whole; nothing under it belongs in git
- `bot.py` filters one Kurigram warning out of the journal (`SkipUploadThrottle`, on the handler
  `configure_logging` installs): the flood wait it sits out for every part of a large upload. Real session
  errors and retries still come through
- `_yt_download.py` disables HTTPS certificate verification globally via `ssl._create_default_https_context`
- Existing code uses broad `except Exception` handlers inherited from upstream; this conflicts with the user's fail-fast rules, so do not copy the pattern into new code
