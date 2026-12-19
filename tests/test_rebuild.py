"""Rebuilding a song from its committed files reproduces every committed output exactly."""

import shutil
from pathlib import Path

import pytest

from pianist import engrave, fingering, hands, player_data, quantize
from pianist.song import Song

SONGS = Path(__file__).resolve().parent.parent / "songs"
INPUTS = ["song.toml", "transcription.mid", "tracking.npz", "keyboard.json"]  # the last two only for a video song


@pytest.mark.parametrize("song_id", sorted(p.name for p in SONGS.iterdir() if (p / "song.toml").exists()))
def test_rebuild_reproduces_committed_outputs(song_id: str, tmp_path: Path) -> None:
    committed = Song.load(SONGS / song_id)
    folder = tmp_path / song_id
    folder.mkdir()
    for name in INPUTS:
        if committed.path(name).exists():
            shutil.copy(committed.path(name), folder / name)
    song = Song.load(folder)

    hands.assign(song)
    quantize.quantize_song(song)
    engrave.engrave(song)
    fingering.fingering(song)
    player_data.write(song)

    for output in ("hands_mid", "both_hands_mid", "musicxml", "fingering", "song_json"):
        rebuilt: Path = getattr(song, output)
        expected: Path = getattr(committed, output)
        assert rebuilt.read_bytes() == expected.read_bytes(), f"{expected.name} differs when rebuilt"
