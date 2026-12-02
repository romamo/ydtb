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
