### Added

- The bot installs as the command `ydtb`: `uv tool install git+https://github.com/romamo/ydtb@vX.Y.Z`
- Every release publishes the image `ghcr.io/romamo/ydtb:X.Y.Z`, built for linux/amd64 and linux/arm64

### Changed

- The code moved into the package `ydtb` under `src/`; run the bot with `ydtb` or `python -m ydtb` instead of `bot.py`
- The systemd unit in `systemd/` is a generic example with example paths
