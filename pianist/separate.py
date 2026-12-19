"""The piano part of a full recording, separated from the other instruments with Demucs."""

import shutil
import subprocess
import tempfile
from pathlib import Path

from .song import Song

MODEL = "htdemucs_6s"  # the Demucs model with a piano part of its own


def separate(song: Song, recording: str) -> None:
    """Write the piano part of `recording` to the song's cache/audio.wav, where transcribe reads it.

    Demucs runs as the `demucs` command on PATH. It raises FileNotFoundError if
    no such command exists.
    """
    demucs = shutil.which("demucs")
    if demucs is None:
        raise FileNotFoundError("demucs not found on PATH: install pianist[separate] with Python 3.13")
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(
            [demucs, "-n", MODEL, "--two-stems", "piano", "-o", out, recording],
            check=True,
            capture_output=True,
        )
        shutil.copy(Path(out, MODEL, Path(recording).stem, "piano.wav"), song.audio)
