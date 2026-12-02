# S-001: Production failure report

status: approved
serves: G-1

## Problem

G-1 asks that a YouTube error found in production goes from issue to release with no person
in the session. Today a failed download leaves only a traceback in the owner's journal, so
someone has to read it, strip out what is private and write the issue by hand (#19, item W-2
of the accepted plan #11). #15 (W-1) gives every download one outcome line with a stable
error class; this spec turns a failure's class into an issue in this repository, written by
the bot itself, without a person and without anything private in it (Q-7).

Anything the bot files is read by agents as an issue from the owner of the token, so its text
must come from the bot's code alone, never from what a user or YouTube supplied: an exception
message can carry a video title or a link, and a title is text an outsider controls.

## Behaviour

Reporting is off unless the owner turns it on with two environment variables, read in
`src/ydtb/config.py` with the others:

| Variable | Meaning |
|---|---|
| `REPORT_REPO` | the repository reports go to, as `owner/name` |
| `REPORT_TOKEN` | a GitHub token allowed to read and create issues there (a fine-grained token with Issues: read and write on that repository alone) |

Setting one without the other stops the bot at start with an error naming the missing one;
a `REPORT_REPO` that isn't `owner/name` stops it too.

When reporting is on, a single-video download that ends with `outcome=failed` (the outcome
line from #15, written in `src/ydtb/plugins/_yt_download.py`) hands its exception to a new
module, `src/ydtb/failure_report.py`, which runs in a worker thread off the event loop:

1. It builds the error class, `module.Class` exactly as the outcome line names it
2. It skips the report when this process already filed or found one for that class since it
   started
3. It searches `REPORT_REPO` for an open issue titled `Production error: <module.Class>`; when
   one exists, it files nothing
4. Otherwise it creates one issue with that title, through the GitHub REST API with the
   standard library's `urllib` (no new dependency, G-3, Q-4)

The issue body is built by the bot's code from these parts only:

- A first line `<!-- ydtb:production-error <module.Class> -->`
- The error class
- The traceback as frames, each `<path>:<line> in <function>`, where `<path>` is relative to
  the package the file belongs to (`ydtb/plugins/streams.py`, `pytubefix/__main__.py`), and a
  frame of a file outside any installed package is shown by its module name alone, so no
  absolute path, user name or host directory appears
- The versions of `ydtb`, `pytubefix`, `kurigram` and Python

It never carries the exception's message, a chat id, a user name, the link, the video id or
the title. A failure to report (an HTTP error, a timeout, a refused token) writes one log line
on the `ydtb.report` logger, `report outcome=failed error=<module.Class>`, naming the reporting
error's class, and changes nothing the user sees: they get the same error message in the chat
as without reporting. A filed report writes `report outcome=filed issue=<number>`, and a
skipped one `report outcome=skipped reason=<seen|open>`.

The README's table of variables lists the two new ones.

## Acceptance criteria

- S-001-1: With `REPORT_REPO` and `REPORT_TOKEN` unset, a failed download makes no request to GitHub
- S-001-2: The bot refuses to start, naming the missing variable, when only one of `REPORT_REPO` and `REPORT_TOKEN` is set, and names `REPORT_REPO` when it isn't `owner/name`
- S-001-3: With both set, a failed download whose error class has no open report creates one issue in `REPORT_REPO` titled `Production error: <module.Class>`, its body's first line `<!-- ydtb:production-error <module.Class> -->`
- S-001-4: A report's body holds the error class, the frames as `<package-relative path>:<line> in <function>`, and the versions of ydtb, pytubefix, kurigram and Python; for a failure whose message, chat id, link, video id and title each carry a known string, none of those strings and no absolute path appears in the title or the body
- S-001-5: A failure whose class already has an open issue titled `Production error: <module.Class>` in `REPORT_REPO` creates no issue
- S-001-6: Two failures of the same class in one process create at most one issue, even when the search does not yet list the first
- S-001-7: When the GitHub request fails, the bot writes `report outcome=failed error=<module.Class>` on `ydtb.report`, and the user receives the same chat message as with reporting off
- S-001-8: A successful download makes no request to GitHub
- S-001-9: The report runs in a worker thread, not on the event loop
- S-001-10: `[project] dependencies` in `pyproject.toml` gains no entry

## Out of scope

- Playlist downloads: they write no outcome line yet, so they report nothing; a later item can add both
- Counting repeats on an open report, reopening a closed one, or closing reports: the issue's own triage does that
- Reading the journal from the owner's deploy repository: the bot reports itself, so the deploy repository only needs the two variables
- Rate limits beyond one issue per class per process and per open issue

## Decisions relied on

- none

## Issues

## Verification
