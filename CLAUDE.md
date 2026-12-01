# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Telegram bot (Kurigram, a maintained Pyrogram fork imported as `pyrogram`) that downloads YouTube videos and playlists via `pytubefix` and sends them back to the chat. Fork of `sanila2007/YouTube_bot_telegram`, extended with per-user YouTube OAuth and a self-hosted systemd deployment.

## Commands

```bash
uv sync --frozen            # install dependencies, dev tools included (uv.lock is the source of truth)
uv run bot.py               # run the bot (needs API_ID, API_HASH, BOT_TOKEN in the environment)
uv run pytest               # tests in tests/; no network, no Telegram
uv run ruff format --check . && uv run ruff check . && uv run mypy   # the other CI checks
uv run test_download.py     # manual smoke script: OAuth + download of a hardcoded URL, no Telegram involved
```

`test_download.py` is a standalone script, not a pytest test: pytest only collects `tests/`, and ruff skips the script. mypy checks every module, strictly only `plugins/streams.py`, `plugins/oauth.py` and `tests/` (the handlers inherited from upstream are not annotated); new modules should join the strict list. Tests replace the network through parameters (`probe=` in `select_from_streams`, `post=` in `OauthInnerTube`) or test subclasses, never by monkeypatching.

Environment variables are read in `config.py`: `API_ID`, `API_HASH`, `BOT_TOKEN` (required), `WORKDIR` (default `./data`), `PROXY` (optional HTTPS proxy passed to pytubefix). Nothing loads `.env` automatically; export the variables or let systemd's `EnvironmentFile` do it.

Python 3.14 is required (`pyproject.toml` and the deploy workflow). The original `pyrogram` package is unmaintained and fails to import on 3.14, which is why the bot depends on `kurigram`; do not add `pyrogram` back. Dependencies are managed in `pyproject.toml` + `uv.lock`. `pytubefix` is pinned to an exact version because `plugins/oauth.py` depends on its private internals; re-check that file when bumping it. `pytubefix` is pinned to a commit of the `romamo/pytubefix` fork for the nsig fix (branch conditions split across lines, player `b485e332`); the fix was merged upstream as JuanBindez/pytubefix#694 and released in 11.3.0, so switch back to a PyPI release from 11.3.0 on, re-checking `plugins/oauth.py`.

## Architecture

`bot.py` creates a single Pyrogram `Client` with `plugins=dict(root="plugins")`. Pyrogram auto-imports every module in `plugins/` and registers its `@Client.on_message` / `@Client.on_callback_query` handlers, so adding a feature means adding a module there; nothing is wired up explicitly. The session file (`bot.session`) and downloaded videos live in `Config.WORKDIR`.

### Single video flow (`plugins/_yt_download.py`)

1. `yt_download` fires on any message matching `yt_regex`
2. Token paths are derived per chat by `get_tokens`: `data/tokens/{chat_id}.json` (OAuth token cache) and `data/tokens/d{chat_id}.json` (pending device code). These paths are hardcoded relative to the cwd, not to `WORKDIR`
3. If the chat has no access token, the handler starts the Google device-code flow, stashes the original message in the in-memory `message_cache`, sends the user the verification URL + code with a **Continue** button, and returns
4. `handle_continue_button` (callback `oauth_continue`) exchanges the device code via `retrieve_bearer_token()`, then re-invokes `yt_download` with the cached message. If Google has not granted access, `retrieve_bearer_token()` raises `AuthorizationPending` (the handler shows an alert and keeps the code) or `DeviceCodeRejected` (expired, unknown or denied code; the handler swaps in a fresh code). `handle_reset_button` (callback `oauth_reset`) discards the pending device code and any cached token via `reset_bearer_token()` and edits the prompt with a fresh code; `message_cache` is kept, so **Continue** still resumes the original link
5. `open_video` from `plugins/streams.py` fetches the player response with the chat's OAuth token. pytubefix forces the TV client for OAuth, and since October 2026 YouTube answers TV with "The page needs to be reloaded.", so `open_video` then reopens the video without OAuth on `ANONYMOUS_CLIENT` (VISION_OS: ANDROID_VR URLs return 403 past the first kilobytes without a poToken)
6. The stream is chosen by `select_stream` and fetched by `download` from `plugins/streams.py`, written to `client.workdir`, sent with `send_video`, then deleted

Every blocking part of the download path (metadata fetch, format probing, the download and the `ffmpeg` merge) runs in a worker thread via `asyncio.to_thread`, so the bot keeps serving other chats while a video downloads, and `DOWNLOAD_SLOTS` in `plugins/streams.py` caps how many downloads run at once. Progress follows the same split: pytubefix calls `Progress.update` in the worker thread, which only writes a per-stream byte counter, while `report_progress` runs as a task on the loop, edits the message every `PROGRESS_INTERVAL` seconds and is cancelled when the download ends. Keep new network or download calls off the loop the same way; note that `youtube.streams` and `playlist.videos` fetch on attribute access, so they belong inside the threaded call, not in front of it.

Large parts of this file are commented out (inline search via `youtubesearchpython`, quality selection buttons). The README and `/help` text still advertise search and quality selection, which are not functional.

### OAuth (`plugins/oauth.py`)

`OauthInnerTube` subclasses pytubefix's `InnerTube` to split its interactive, blocking `fetch_bearer_token` (print + `input()`) into two non-blocking steps suited to a chat bot: `request_bearer_token()` (obtain or reuse a device code persisted in `device_file`, replacing an expired or corrupt one; returns `{url, code}`) and `retrieve_bearer_token()` (exchange it for tokens, cache them via `cache_tokens()`, delete `device_file`). Every request to Google goes through the `post` parameter (default `post_json`, built on pytubefix's private `request._execute_request`), including the token refresh, which overrides pytubefix's `refresh_bearer_token` for that reason; it also imports the private `_client_id` and `_client_secret`. If the cached refresh token is revoked (`400 invalid_grant`), the constructor deletes the token file so the device flow starts over.

### Stream selection (`plugins/streams.py`)

YouTube intermittently answers 403 for individual formats (in September 2026 the progressive itag 18 was rejected on every client for a while, then served again). `select_stream` fetches the formats and hands them to `select_from_streams`, which probes candidates with a one-byte GET (the listed `contentLength` says nothing about whether a format is served; in November 2026 TV listed itag 18 but answered 403 to every request for it) and returns `PREFERRED_RESOLUTION` (360p) when it is actually served, otherwise the lowest resolution that is: progressive streams first, then H.264 video-only streams paired with an audio stream. `download` merges the two parts with `ffmpeg -c copy`, using the binary bundled in the `imageio-ffmpeg` dependency, so no system `ffmpeg` is needed.

### Playlists (`plugins/_yt_playlist.py`)

`/playlist_aud <link>` and any message matching `PLAYLIST_REGEX` download sequentially into `downloads/`. This path does not use OAuth, the proxy, or `WORKDIR`. A playlist URL containing `watch?v=` can match both the playlist and the single-video handlers.

## CI and deployment

`.github/workflows/ci.yml` runs ruff format, ruff lint, mypy and pytest on Python 3.14 for every pull request. The repository is public, so CI runs on GitHub-hosted runners: pull request code, forks included, never runs on the production host. Only the deploy job uses the self-hosted runner `ydtb_h1`, and only for pushes to `main`.

`.github/workflows/deployment_main.yml` runs on every push to `main`: it first calls `ci.yml`, and only when that passes deploys on `ydtb_h1`: `uv sync --frozen`, rsync the checkout to `~/main/` (files under `~/main/data/` are protected from `--delete`), then restart the bot. The runner cannot call `systemctl restart`, but it runs as the service user, so the restart step sends `SIGTERM` to the service's `MainPID`, relies on `Restart=always` to start the new code, and fails the job if no new PID appears or the new process does not survive 15 seconds. The service is `systemd/ydtb.service`, which runs `uv run bot.py` from `/home/ydtb/main` with env from `/home/ydtb/.env` and `systemd/ydtb.ini`. Pushing to `main` is a production deploy.

## Notes

- `data/` holds the Pyrogram session and users' Google OAuth tokens and is gitignored; only the already tracked `data/tokens/.empty` placeholder belongs in git
- `bot.py` filters one Kurigram warning out of the journal: the flood wait it sits out for every part of a
  large upload. Real session errors and retries still come through
- `_yt_download.py` disables HTTPS certificate verification globally via `ssl._create_default_https_context`
- Existing code uses broad `except Exception` handlers inherited from upstream; this conflicts with the user's fail-fast rules, so do not copy the pattern into new code
