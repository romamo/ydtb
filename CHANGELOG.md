# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.6.2] - 2026-12-21

### Fixed

- Downloads work again on YouTube's player `fa0822aa`, which failed with `RegexMatchError: get_initial_function_name` since 2026-12-16: `pytubefix` is repinned to the fork's `main`, whose URL-builder search now allows the line break the minifier put inside the builder's set call, on the pytubefix 11.4.0 base (#51)

## [0.6.1] - 2026-12-08

### Fixed

- Sign-in: an unreadable token file reads as a revoked sign-in (dropped, a new code offered, Reset works on it) instead of locking the user out; the formats and the title of a video are read under the user's lock, and a token refused there is dropped as in opening the video; a link in a group from a user who isn't signed in requests no device code, and a revoked token found there is told to the user (#46)

## [0.6.0] - 2026-12-08

### Changed

- Users sign in with their Google account again before their first download, since YouTube refuses the anonymous client as a bot from datacenter addresses: the bot shows a code to enter at Google's device page, with **Continue** (downloads the link once Google approves) and **Reset** (a new code) buttons, in a private chat only, and opens every video on that user's token, in groups too. There is no anonymous fallback: when YouTube refuses the signed-in account, or the sign-in expired or was revoked, the user is told why. Tokens are kept per Telegram user in `data/tokens/`, readable only by the bot's OS user, so keep `data/` private; a token a private chat kept before 0.3.0 is used again. A sign-in failure is logged on `ydtb.sign_in` with its error class and frames, never a token or a code (#42)

## [0.5.1] - 2026-12-08

### Fixed

- Downloads work again on YouTube's players `05692067`, `4478f82b` and `b485e332`, which failed with `RegexMatchError` since 2026-12-05: `pytubefix` is repinned to a fork commit that solves the signature and `n` through the player's URL builder (#39)

## [0.5.0] - 2026-12-02

### Changed

- Every journal line is now one JSON object with `ts`, `level` and `logger`, then an `event` and its fields or a `message`; owners who filter the journal by text must adapt their filters. The bot writes a `start` event with the installed versions at startup, and every single-video download ends in one `download` event whose failure carries `error` (the exception's class) and `frames` (its traceback, with paths relative to the package); the raw traceback, whose message could hold a link or a title, no longer appears. The README documents the keys (#33)

## [0.4.0] - 2026-12-02

### Changed

- The Docker image, the systemd example and `.gitignore` no longer mention users' OAuth tokens, and the repository no longer tracks a placeholder for the unused `data/tokens/` folder (#30)

## [0.3.0] - 2026-12-02

### Added

- Every single-video download ends in one journal line on the `ydtb.download` logger, `download outcome=ok peak_rss_mb=<n>` or `download outcome=failed error=<module.Class> peak_rss_mb=<n>`, naming no chat, user, link or video; the bot's own INFO lines now reach the journal, and log lines carry their level and logger name (#15)

### Changed

- Playlist downloads go into `WORKDIR` (default `./data`), as single videos do, instead of `downloads/` under the working directory; a leftover `downloads/` folder can be deleted (#16)
- Users are no longer asked to sign in with Google before a download: since October 2026 YouTube rejects the signed-in client, so the sign-in changed nothing, and every video is now fetched anonymously at once. A Continue or Reset button left in an old sign-in prompt answers that no sign-in is needed. Owners may delete `data/tokens/`, which is no longer read or written (#18)

### Fixed

- `/help` and `/start` list only what works (a video link, a playlist link and `/playlist_aud`) and no longer promise search or quality selection or show a Search YouTube button that nothing answered (#17)

## [0.2.1] - 2026-12-01

### Fixed

- Downloads: a video whose title contains `/` failed when its video and audio parts were merged; the merged file is now always named inside the download folder (#5)

### Security

- Dependencies: the lock moves `aiohttp` from 3.12.15 to 3.14.5 and `idna` from 3.10 to 3.20, closing 50 Dependabot alerts; `yarl` follows from 1.20.1 to 1.25.1 (#6)

## [0.2.0] - 2026-12-01

### Added

- The bot installs as the command `ydtb`: `uv tool install git+https://github.com/romamo/ydtb@vX.Y.Z`
- Every release publishes the image `ghcr.io/romamo/ydtb:X.Y.Z`, built for linux/amd64 and linux/arm64

### Changed

- The code moved into the package `ydtb` under `src/`; run the bot with `ydtb` or `python -m ydtb` instead of `bot.py`
- The systemd unit in `systemd/` is a generic example with example paths

## [0.1.0] - 2026-12-01

### Added

- The bot as published: single videos and playlists downloaded from YouTube and sent back to the chat, with per-user YouTube sign-in through Google's device flow

[Unreleased]: https://github.com/romamo/ydtb/compare/v0.6.2...HEAD
[0.6.2]: https://github.com/romamo/ydtb/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/romamo/ydtb/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/romamo/ydtb/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/romamo/ydtb/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/romamo/ydtb/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/romamo/ydtb/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/romamo/ydtb/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/romamo/ydtb/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/romamo/ydtb/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/romamo/ydtb/releases/tag/v0.1.0
