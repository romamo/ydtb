"""A Telegram user signed in to YouTube, for tests that drive the download handler."""

import json
import time
from dataclasses import dataclass
from pathlib import Path

from ydtb.plugins.oauth import TokenFiles

USER_ID = 2718281828
# A token the tests sign in with; it must never reach the journal
ACCESS_TOKEN = 'access-token-marker-5d1e'
REFRESH_TOKEN = 'refresh-token-marker-c07b'


@dataclass
class User:
    id: int = USER_ID


def sign_in(workdir: Path, user_id: int = USER_ID) -> TokenFiles:
    """Cache a token that has not expired, so the handler opens videos without asking Google anything."""
    files = TokenFiles.of(workdir, user_id)
    files.make_folder()
    files.token.write_text(
        json.dumps(
            {
                'access_token': ACCESS_TOKEN,
                'refresh_token': REFRESH_TOKEN,
                'expires': time.time() + 3600,
                'visitorData': None,
                'po_token': None,
            }
        ),
        encoding='utf-8',
    )
    return files
