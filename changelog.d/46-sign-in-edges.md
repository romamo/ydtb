### Fixed

- Sign-in: an unreadable token file reads as a revoked sign-in (dropped, a new code offered, Reset works on it) instead of locking the user out; the formats and the title of a video are read under the user's lock, and a token refused there is dropped as in opening the video; a link in a group from a user who isn't signed in requests no device code, and a revoked token found there is told to the user (#46)
