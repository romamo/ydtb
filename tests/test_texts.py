import pytest

from ydtb.plugins._start import start_text
from ydtb.plugins.help import HELP_TEXT

TEXTS = {'help': HELP_TEXT, 'start': start_text('Ada')}


@pytest.mark.parametrize('name', TEXTS)
@pytest.mark.parametrize('word', ['search', 'inline', 'quality'])
def test_text_promises_nothing_the_bot_does_not_do(name: str, word: str) -> None:
    assert word not in TEXTS[name].lower()


@pytest.mark.parametrize('name', TEXTS)
def test_text_names_the_playlist_audio_command(name: str) -> None:
    assert '/playlist_aud' in TEXTS[name]


def test_start_greets_the_user_by_first_name() -> None:
    assert start_text('Ada').startswith('Hello Ada!')
