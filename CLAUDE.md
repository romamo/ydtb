# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Telegram bot (Kurigram, a maintained Pyrogram fork imported as `pyrogram`) that downloads YouTube videos and playlists via `pytubefix` and sends them back to the chat. Fork of `sanila2007/YouTube_bot_telegram`. Each user signs in to their own YouTube account through Google's device-code flow, and every single video is opened on that user's token; there is no anonymous fallback (#42). Packaged as `ydtb` (`src/ydtb/`), released by shipmill as a git tag and a GHCR image. Where it is heading is in `docs/product.md`.

## Commands

```bash
uv sync --frozen            # install dependencies, dev tools included (uv.lock is the source of truth)
uv run ydtb                 # run the bot (needs API_ID, API_HASH, BOT_TOKEN in the environment)
uv run pytest               # tests in tests/; no network, no Telegram
uv run ruff format --check . && uv run ruff check . && uv run mypy   # the other CI checks
uv run test_download.py     # manual smoke script: device sign-in on stdin + download of a hardcoded URL, no Telegram involved
```

`test_download.py` is a standalone script, not a pytest test: pytest only collects `tests/`, and ruff skips the script. mypy checks every module, strictly only `bot.py`, `download_log.py`, `plugins/oauth.py`, `plugins/streams.py` and `tests/` (the handlers inherited from upstream are not annotated); new modules should join the strict list. Tests replace the network through parameters (`probe=` in `select_from_streams`, `open_youtube=` in `open_video`, `post=` in `plugins/oauth.py` and in the button handlers' `continue_pressed` and `reset_pressed`) or test subclasses, never by monkeypatching.

Paths below are relative to `src/ydtb/`. Environment variables are read in `config.py`: `API_ID`, `API_HASH`, `BOT_TOKEN` (required), `WORKDIR` (default `./data`), `PROXY` (optional HTTPS proxy passed to pytubefix). Nothing loads `.env` automatically; export the variables, pass them to `docker run`, or let systemd's `EnvironmentFile` do it.

Python 3.14 is required (`pyproject.toml`, CI and the `Dockerfile`). The original `pyrogram` package is unmaintained and fails to import on 3.14, which is why the bot depends on `kurigram`; do not add `pyrogram` back. Dependencies are managed in `pyproject.toml` + `uv.lock`. `pytubefix` is pinned to a commit of the `romamo/pytubefix` fork's `main` (pytubefix 11.4.0 plus the fork's fixes) that solves the signature and `n` of YouTube's TCL player variant (`player_ias_tcl`, served to VISION_OS), which since December 2026 has no standalone signature function: the fork finds the function that builds a stream URL and runs it in pytubefix's Node runner (`nodejs-wheel-binaries`, already a pytubefix dependency), as yt-dlp does (#39, #40). It solves players `4478f82b`, `05692067`, `b485e332` and `fa0822aa`; in `fa0822aa` the minifier put a line break inside the builder's set call, which the fork's search now allows (#51). Upstream has no such fix yet (PyPI 11.4.0 still raises `RegexMatchError` on these players), so stay on the fork until a PyPI release solves them.

## Architecture

`bot.main()` (the `ydtb` command) creates a single Pyrogram `Client` with `plugins=PLUGINS`. Kurigram imports the modules listed in `PLUGINS["include"]` from `ydtb.plugins` and registers their `@Client.on_message` / `@Client.on_callback_query` handlers. Kurigram's default, walking `root` as a folder relative to the cwd, does not work for an installed package, so a new handler module must be added to that list; `tests/test_package.py` fails when one is missing. The session file (`bot.session`) and downloaded videos live in `Config.WORKDIR`.

### Single video flow (`plugins/_yt_download.py`)

1. `yt_download` fires on any message matching `yt_regex`. `signed_in` first checks the sender's token (`check_sign_in`, in a worker thread, refreshing an expired one): a user without one, or whose refresh token Google revoked (told so), gets the device-code prompt with **Continue** and **Reset** buttons, the link is kept in the in-memory `pending_links` by user id, and the handler returns without a download event. The prompt is shown in private chats only: in a group anyone could enter the code first, so a group gets `PRIVATE_ONLY` instead, while a user already signed in downloads there too. A message with no `from_user` is told a sign-in needs a user. Each sign-in step, and the `open_video` call that may refresh the token, runs under the user's `user_lock`, so a double press of Continue or two links at once never race on the token file or the pending code. A signed-in user's link then runs `deliver_video` inside `logged_download()` from `download_log.py`, which ends every download, successful or failed, in exactly one `download` event on the `ydtb.download` logger: `"outcome": "ok"` (INFO) or `"outcome": "failed"` (ERROR) with `error` (the exception's `module.Class`) and `frames`, plus `peak_rss_mb`. A failure caught at the handler's boundary is passed to `outcome.failed(e)` and reported to the chat; no raw traceback is printed, since its message may hold a link or a title, and the event's `frames` take its place. An exception escaping the boundary counts as a failure too. The line carries the exception's class and frames, never its message, and no chat id, user, link, video id or title (`docs/product.md` Q-7, spec 001): keep it that way. `bot.configure_logging()` installs `JsonFormatter` from `download_log.py` on stderr, so every record, a library's too, is one JSON object per line (`ts`, `level`, `logger`, then `event` and its fields via `extra=event(...)`, or `message`; `error` and `frames` for a record with exception information, never its text). The README documents the keys as a contract: changing one goes through the design gate. It lets the `ydtb` loggers through from INFO while other libraries stay at WARNING, and `bot.main()` writes the `start` event with the installed versions
2. `open_video` from `plugins/streams.py` fetches the player response on the user's token (pytubefix forces the TV client for OAuth), with pytubefix's client fallback disabled and an `oauth_verifier` that raises `SignInRequired`, so pytubefix never waits on stdin. There is no anonymous fallback (Roman's decision in #42): from a datacenter address YouTube refuses the anonymous client with `BotDetection`, and when it refuses the signed-in client with one of `CLIENT_UNAVAILABLE_REASONS`, `open_video` raises `SignedInClientRefused` with YouTube's reason, which the chat shows. A token refused while the video opens (a 401, or `invalid_grant` on pytubefix's own refresh) is deleted and raises `SignInRevoked`, so the next link asks the user to sign in again. Versions 0.3.0 to 0.5.1 opened every video anonymously after #18; do not bring that back without a decision
3. The buttons carry the user's id (`oauth_continue:<id>`, `oauth_reset:<id>`), and a press by anyone else is refused. `continue_pressed` exchanges the approved code (`continue_sign_in`): pending keeps the prompt, an expired or denied code is replaced in place, and a granted one resumes the link from `pending_links` through `yt_download`. `reset_pressed` drops the token and code and shows a new code, keeping the link. `answer_old_sign_in_button` answers the id-less buttons of prompts sent by versions before 0.3.0. A failure of the sign-in itself is reported to the user and logged on `ydtb.sign_in` with the error class and frames only: no line may hold a token, a device code or a user code
4. The stream is chosen by `select_stream` and fetched by `download` from `plugins/streams.py`, written to `client.workdir`, sent with `send_video`, then deleted

Every blocking part of the download path (metadata fetch, format probing, the download and the `ffmpeg` merge) runs in a worker thread via `asyncio.to_thread`, so the bot keeps serving other chats while a video downloads, and `DOWNLOAD_SLOTS` in `plugins/streams.py` caps how many downloads run at once. Progress follows the same split: pytubefix calls `Progress.update` in the worker thread, which only writes a per-stream byte counter, while `report_progress` runs as a task on the loop, edits the message every `PROGRESS_INTERVAL` seconds and is cancelled when the download ends. Keep new network or download calls off the loop the same way; note that `youtube.streams` and `playlist.videos` fetch on attribute access, so they belong inside the threaded call, not in front of it.

Large parts of this file are commented out (inline search via `youtubesearchpython`, quality selection buttons). `/help` (`HELP_TEXT` in `plugins/help.py`) and `/start` (`start_text` in `plugins/_start.py`) list only what works, and `tests/test_texts.py` keeps search and quality selection out of them.

### Sign-in (`plugins/oauth.py`)

`TokenFiles.of(workdir, user_id)` names one Telegram user's files: `tokens/<user id>.json` (the OAuth token cache) and `tokens/d<user id>.json` (the pending device code) under `client.workdir`, in a folder made `0700`, each file written `0600`. Keying by user, not by chat, keeps one user's token from another in a group (`docs/product.md` Q-5). `OauthInnerTube` subclasses pytubefix's `InnerTube` to split its interactive, blocking `fetch_bearer_token` (print + `input()`) into two non-blocking steps suited to a chat bot: `request_bearer_token()` (obtain or reuse a device code, replacing an expired or corrupt one; returns a `DevicePrompt`) and `retrieve_bearer_token()` (exchange it for tokens, raising `AuthorizationPending` or `DeviceCodeRejected`, cache them, delete the device file). Every request to Google goes through the `post` parameter (default `post_json`, built on pytubefix's private `request._execute_request`), including the token refresh, which overrides pytubefix's `refresh_bearer_token` for that reason; it also imports the private `_client_id` and `_client_secret`, so re-check this file when bumping `pytubefix`. If the cached refresh token is revoked (`400 invalid_grant`), the constructor deletes the token file and sets `revoked`. `check_sign_in`, `continue_sign_in` and `reset_sign_in` are what the handlers call.

### Stream selection (`plugins/streams.py`)

YouTube intermittently answers 403 for individual formats (in September 2026 the progressive itag 18 was rejected on every client for a while, then served again). `select_stream` fetches the formats and hands them to `select_from_streams`, which probes candidates with a one-byte GET (the listed `contentLength` says nothing about whether a format is served; in November 2026 TV listed itag 18 but answered 403 to every request for it) and returns `PREFERRED_RESOLUTION` (360p) when it is actually served, otherwise the lowest resolution that is: progressive streams first, then H.264 video-only streams paired with an audio stream. `download` merges the two parts with `ffmpeg -c copy`, using the binary bundled in the `imageio-ffmpeg` dependency, so no system `ffmpeg` is needed.

### Playlists (`plugins/_yt_playlist.py`)

`/playlist_aud <link>` and any message matching `PLAYLIST_REGEX` download sequentially into `client.workdir` (the folder `playlist_folder` returns), deleting each file once sent. This path does not use the proxy. A playlist URL containing `watch?v=` can match both the playlist and the single-video handlers.

## CI and releases

`.github/workflows/ci.yml` runs on GitHub-hosted runners for every pull request and push to `main`: ruff format, ruff lint, mypy and pytest (`checks`), then `package`, which builds the wheel, imports every handler module from it outside the checkout, and builds the Docker image. shipmill's release workflow calls it with `ref` to check a release commit.

Releases follow `.github/shipmill.toml` (start in `dry-run`): the `stable` lane releases `main` after every batch of merges, its version bumped from the CHANGELOG headings, and `hotfix` releases from `release/X.Y` by hand. Each pull request adds its entry as a file in `changelog.d/` instead of editing `CHANGELOG.md`. A stable or hotfix release tags `vX.Y.Z`, opens a GitHub release and dispatches `.github/workflows/publish.yml`, which pushes `ghcr.io/romamo/ydtb:X.Y.Z` and `:latest` for linux/amd64 and linux/arm64. `uv tool install git+https://github.com/romamo/ydtb@vX.Y.Z` installs a release directly.

This repository deploys nothing. Owners deploy a release from their own infrastructure; `systemd/` is a generic example. Agent sessions triage, fix and land here through the shipmill gate (`[agents]` and `[autonomy]` in the policy). Production incidents come in only anonymised (`docs/product.md` Q-7): an error class and a minimal reproduction, never chat ids, user names, users' video titles or host details.

## Notes

- `data/` holds the Pyrogram session and users' tokens, and is gitignored as a whole; nothing under it belongs in git
- `bot.py` filters one Kurigram warning out of the journal (`SkipUploadThrottle`, on the handler
  `configure_logging` installs): the flood wait it sits out for every part of a large upload. Real session
  errors and retries still come through
- `_yt_download.py` disables HTTPS certificate verification globally via `ssl._create_default_https_context`

## Coding rules

Every change follows the rules in `DEVELOPMENT.md`:

@DEVELOPMENT.md
