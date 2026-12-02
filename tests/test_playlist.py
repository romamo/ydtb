from pathlib import Path

from ydtb.plugins._yt_playlist import playlist_folder


def test_playlist_downloads_go_into_the_given_workdir(tmp_path: Path) -> None:
    workdir = tmp_path / 'work'

    folder = Path(playlist_folder(workdir))

    assert folder == workdir
    assert not folder.resolve().is_relative_to(Path.cwd() / 'downloads')
