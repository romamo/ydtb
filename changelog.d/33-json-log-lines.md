### Changed

- Every journal line is now one JSON object with `ts`, `level` and `logger`, then an `event` and its fields or a `message`; owners who filter the journal by text must adapt their filters. The bot writes a `start` event with the installed versions at startup, and every single-video download ends in one `download` event whose failure carries `error` (the exception's class) and `frames` (its traceback, with paths relative to the package); the raw traceback, whose message could hold a link or a title, no longer appears. The README documents the keys (#33)
