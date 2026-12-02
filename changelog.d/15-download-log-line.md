### Added

- Every single-video download ends in one journal line on the `ydtb.download` logger, `download outcome=ok peak_rss_mb=<n>` or `download outcome=failed error=<module.Class> peak_rss_mb=<n>`, naming no chat, user, link or video; the bot's own INFO lines now reach the journal, and log lines carry their level and logger name (#15)
