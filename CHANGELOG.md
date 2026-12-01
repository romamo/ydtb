# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

[Unreleased]: https://github.com/romamo/ydtb/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/romamo/ydtb/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/romamo/ydtb/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/romamo/ydtb/releases/tag/v0.1.0
