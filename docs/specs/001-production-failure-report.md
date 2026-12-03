# S-001: Production failure report

status: built
serves: G-1

## Problem

G-1 asks that a YouTube error found in production goes from issue to release with no person
in the session. Today a failed download leaves a raw traceback in the owner's journal next to
the outcome line from #15 (`download outcome=failed error=<module.Class> peak_rss_mb=<n>`), so
someone has to read it, strip out what is private and write the issue by hand (#19, item W-2
of the accepted plan #11).

The bot does not file the issue itself (D-1): a log collector outside the bot reads the
journal and files it. That collector needs every line in a format it can parse without a
pattern per field, and a failure's line has to carry everything a report holds, so the
collector never reads the raw traceback, whose message may hold a link or a title (Q-7). This
spec sets that format; where the collector lives is decided separately.

## Behaviour

**Every line is one JSON object.** `configure_logging` in `src/ydtb/bot.py` installs a
formatter, written with the standard library's `logging` and `json` (no new dependency, G-3),
that writes each log record to stderr as one JSON object on one line, for the bot's own
loggers and every library's alike. Which records come through stays as today: the `ydtb`
loggers from INFO, every other logger from WARNING, and Kurigram's upload-throttle wait
filtered out. Every object has:

| Key | Value |
|---|---|
| `ts` | the record's time in UTC, ISO 8601 with milliseconds, such as `2026-12-02T09:17:00.123Z` |
| `level` | the level name, such as `INFO` or `WARNING` |
| `logger` | the logger's name, such as `ydtb.download` or `pyrogram.session.session` |

A record the bot writes as an event adds `event` and that event's fields; any other record
adds `message`, its formatted message. A record with exception information adds `error` and
`frames` (below) and never the exception's text.

**The start event.** When the bot starts, `ydtb.bot` writes one INFO line with
`"event": "start"` and `versions`, an object with the installed versions of `ydtb`,
`pytubefix`, `kurigram` and `python`.

**The download outcome event.** Every single-video download ends in exactly one line on
`ydtb.download`, as `logged_download` in `src/ydtb/download_log.py` guarantees today, now with
`"event": "download"`:

| Key | On success | On failure |
|---|---|---|
| `level` | `INFO` | `ERROR` |
| `outcome` | `ok` | `failed` |
| `peak_rss_mb` | the process's peak RSS in whole MiB | the same |
| `error` | absent | the exception's qualified class, `module.Class` |
| `frames` | absent | the exception's traceback, outermost first, each frame an object `{"file", "line", "function"}` |

A frame's `file` is the path relative to the `sys.path` entry that holds it, so the
package's own name leads (`ydtb/plugins/streams.py`, `pytubefix/__main__.py`), and a file
under no `sys.path` entry is given by its module name alone: no absolute path, user name or
host directory appears.

`yt_download` in `src/ydtb/plugins/_yt_download.py` no longer calls
`traceback.print_exception`: the outcome line's `error` and `frames` take the traceback's
place in the journal. The user still gets the same error message in the chat.

**The format is a contract.** The README documents the keys above, and a change to a key or
an event is a contract change (the design gate). The collector reads only the `start` and
`download` events, never a `message`.

**What the collector does with it.** The collector is not built in this repository, but the
maintainer settled what it files (#29): one issue titled `Production error: <module.Class>`,
whose body holds the error class, the frames and the versions, and nothing a user or YouTube
supplied (no exception message, link, video id or title); at most one open issue per error
class, checked by its title, and one per class per collector process, so a burst of the same
failure files one issue and a repeat while it is open files nothing. The log carries all of
it and nothing else.

## Acceptance criteria

- S-001-1: Every record that reaches stderr through `logging` is exactly one line that parses as a JSON object with `ts` (UTC, ISO 8601 with milliseconds, ending `Z`), `level` and `logger`, including a message that contains a newline
- S-001-2: At start the bot writes one line with `"event": "start"`, `"logger": "ydtb.bot"`, and `versions` holding the installed versions of `ydtb`, `pytubefix`, `kurigram` and `python`
- S-001-3: A successful download writes exactly one `ydtb.download` line, with `"event": "download"`, `"level": "INFO"`, `"outcome": "ok"`, an integer `peak_rss_mb`, and no `error` or `frames` key
- S-001-4: A failed download writes exactly one `ydtb.download` line, with `"event": "download"`, `"level": "ERROR"`, `"outcome": "failed"`, `error` the exception's `module.Class`, an integer `peak_rss_mb`, and `frames` a list of `{"file", "line", "function"}` objects for the exception's traceback, outermost first
- S-001-5: Each frame's `file` is relative to the `sys.path` entry that holds it (`ydtb/...` for the bot's own code), and a file under no `sys.path` entry is given by its module name
- S-001-6: For a failure whose message, chat id, link, video id and title each carry a known string, no `start` or `download` event contains any of those strings or an absolute path, and no raw traceback is written; a library's own warning keeps its text under `message` (S-001-7, D-3)
- S-001-7: A library's warning reaches stderr as a JSON line with its `logger` and its text under `message`; a record logged with exception information carries `error` and `frames` and not the exception's text
- S-001-8: Kurigram's INFO lines and its upload-throttle wait still don't reach stderr
- S-001-9: On a failed download the user receives the same chat message as before this change
- S-001-10: `[project] dependencies` in `pyproject.toml` gains no entry

## Out of scope

- The collector itself and where it runs: decided separately (D-1); #19 stays open until it files the issues
- Playlist downloads: they write no outcome line yet, so they report nothing; a later item can add both
- The frames of an exception's cause or context (`__cause__`, `__context__`): only the exception's own traceback is logged
- Counting repeats on an open report, reopening a closed one, or closing reports: the issue's own triage does that
- Scrubbing a library's own warnings: one may name a video (pytubefix's `UnknownVideoError` logs `Video ID: <id>`), and its text stays under `message` in the owner's journal, which the collector never reads (D-3, #35)

## Decisions relied on

- D-1
- D-3

## Issues

- romamo/ydtb#33: S-001-1, S-001-2, S-001-3, S-001-4, S-001-5, S-001-6, S-001-7, S-001-8, S-001-9, S-001-10

## Verification

All in `tests/test_journal.py`:

- S-001-1: `test_s001_1_every_record_is_one_json_line_with_ts_level_and_logger`
- S-001-2: `test_s001_2_the_start_event_names_the_installed_versions`
- S-001-3: `test_s001_3_a_successful_download_writes_one_ok_event`
- S-001-4: `test_s001_4_a_failed_download_writes_one_failed_event_with_its_frames`, `test_s001_4_the_handlers_failure_frames_run_from_the_handler_to_the_raise`
- S-001-5: `test_s001_5_the_bots_own_frames_are_relative_to_its_package_root`, `test_s001_5_a_file_takes_the_longest_sys_path_entry_holding_it`, `test_s001_5_a_file_under_no_sys_path_entry_is_given_by_its_module`
- S-001-6: `test_s001_6_a_failed_download_writes_nothing_private_to_stderr`
- S-001-7: `test_s001_7_a_library_warning_keeps_its_logger_and_text`, `test_s001_7_a_library_exception_carries_error_and_frames_and_not_its_text`, `test_s001_7_a_message_quoting_the_exceptions_repr_leaves_out_its_text`
- S-001-8: `test_s001_8_kurigram_info_and_the_upload_throttle_wait_stay_out`
- S-001-9: `test_s001_9_the_user_gets_the_same_error_message`
- S-001-10: `test_s001_10_no_runtime_dependency_is_added`
