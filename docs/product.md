# ydtb

## Mission

A minimalist Telegram bot that downloads YouTube videos and playlists: few dependencies, small resource needs, deployed by its owner with one command on a cheap or free VPS or in a container. Also Shipmill's full-cycle pilot on a small production service.

## Users

- U-1: User: sends a YouTube link, receives video or audio, sets their own preferences and signs in to their own YouTube account
- U-2: Owner: deploys the bot, holds its tokens and server, sets the limits (maximum quality and the like)

## Goals

- G-1: A YouTube error found in production is fixed and deployed by an agent with no person in the session. Check: one issue goes issue -> PR -> merge -> release -> deployed by the owner's deploy repo, with no human commit. By: 2026-12-31
- G-2: Held: The bot runs on a VM with 1 vCPU and 1 GB RAM. Threshold: peak RSS of the bot process during a 360p download <= 256 MB (for reference: the python process idles at about 90 MB in production, its uv run wrapper holds another ~28 MB). Source: the per-download log line (Q-6)
- G-3: Held: At most 4 direct runtime dependencies. Threshold: <= 4 entries in [project] dependencies. Source: a CI check on pyproject.toml
- G-4: One-command deploy. Check: someone new to the repo brings the bot up from the README alone, with one command on a clean VPS and with one docker run, tested on Hetzner (CX22), Oracle Cloud Always Free and GCP e2-micro. By: 2027-01-31
- G-5: Per-user preferences (default quality, video or audio, search by query, quality capped by the owner's limit), stored in files, no database. Check: a user changes their quality with a command and the next download uses it. By: 2027-02-28
- G-6: Each user downloads as their own YouTube account; the route is undecided (TV-client OAuth returning, browser cookies, or MWEB with poToken, which needs node and would hit G-3). Check: a video that needs sign-in downloads for a signed-in user and fails anonymously. By: 2027-03-31
- G-7: Held: CI on a pull request stays fast enough for an agent to wait on it. Threshold: median at most 3 minutes and p90 at most 10 minutes over the last 14 days, per head commit from its first run's start to its last run's end. Source: pull-request runs of the CI workflow, read by the portfolio's morning brief

## Non-goals

- N-1: Sites other than YouTube
- N-2: A database, queues, a web interface
- N-3: Quality above the owner's limit; 360p by default
- N-4: Access control to the bot: it is handled at the Telegram bot level, outside this repo

## Quality bar

- Q-1: Every merge passes CI (ruff, mypy, pytest) before it deploys
- Q-2: No user's OAuth token or session file leaves the server or enters git
- Q-3: A change to the download path keeps a test that fails without it
- Q-4: A new runtime dependency only through Roman's decision (needs-decision)
- Q-5: One user's preferences and tokens are not readable by another user, covered by a test
- Q-6: Every download writes one log line with its outcome (success, or the error class) and its peak RSS
- Q-7: Production incidents enter this public repo only anonymised, as an error class and a minimal reproduction: no chat ids, user names, video titles from users or host details
