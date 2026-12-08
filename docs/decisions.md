# Decisions

Rules the maintainers settled, numbered in order. Triage designs and code reviews check
every change against the entries whose "Applies to" it touches. Change a rule by adding an
entry that supersedes it, never by editing an old one.

## D-1: The bot logs, an external collector reports

- Decided: 2026-12-02, in romamo/ydtb#29
- Rule: The bot never files issues or talks to GitHub itself. It writes every log line to stderr as one JSON object per line, in a format it keeps stable, and a log collector outside the bot reads those lines and files the production error reports. Where the collector lives is decided on its own
- Why: Keeps a GitHub token off the bot's host and the bot free of a reporting client; any collector can read a stable, machine-readable format without a pattern per field
- Applies to: src/ydtb/bot.py, src/ydtb/download_log.py, logging, production error reports
- Enforced by: tests of the log format (S-001); review

## D-2: The production log collector lives in Cloudfall

- Decided: 2026-12-02, in romamo/ydtb#32
- Rule: The collector D-1 left open is Cloudfall's: a generic log rule over Loki and a github-issue receiver the application declares (cloudfall-dev/cloudfall#646, #650). The bot runs on a Cloudfall-managed host, and the owner's deploy repository declares the rule and the receiver. This repository holds no collector code; its part stays the log format spec 001 fixes
- Why: A generic Cloudfall feature serves every product it hosts, and keeps the issue-filing token and the log reading with the platform that already runs the service
- Applies to: production error reports, logging, deploy
- Enforced by: review

## D-3: Privacy holds for the events, not a library's warning text

- Decided: 2026-12-03, in romamo/ydtb#35
- Rule: The `start` and `download` events, the only lines the collector reads, never hold a message, chat id, link, video id, title or absolute path. A library's own warning keeps its text under `message` in the owner's journal, even when it names a video (pytubefix's `UnknownVideoError` logs `Video ID: <id>`); the bot does not filter or rewrite it
- Why: The journal stays on the owner's server and no public issue is built from a `message`, so Q-7 holds; the warning's full text is what the owner debugs from
- Applies to: src/ydtb/bot.py, src/ydtb/download_log.py, logging, docs/specs/001-production-failure-report.md
- Enforced by: tests of the log format (S-001-6, S-001-7); review

## D-4: Every video opens on the user's own sign-in, with no anonymous fallback

- Decided: 2026-12-08, in romamo/ydtb#42
- Rule: Each Telegram user signs in to their own YouTube account through Google's device-code flow, and every single video they ask for is opened on that user's OAuth token. The bot never falls back to the anonymous client: when YouTube refuses the signed-in client, or the sign-in expired or was revoked, the user is told why. Tokens are kept per Telegram user id (never per chat) under the bot's working directory, readable only by the bot's OS user, and no log line holds a token, a device code or a user code. This supersedes #18, which opened every video anonymously
- Why: From a datacenter address YouTube refuses the anonymous client as a bot (#42), while the signed-in TV client gets through; a silent fallback hides from the user why a download failed. Keying by user keeps one member's token from the rest of a group (Q-5)
- Applies to: src/ydtb/plugins/oauth.py, src/ydtb/plugins/streams.py, src/ydtb/plugins/_yt_download.py, sign-in, logging
- Enforced by: tests of the sign-in and `open_video` (tests/test_oauth.py, tests/test_sign_in.py, tests/test_streams.py); review
