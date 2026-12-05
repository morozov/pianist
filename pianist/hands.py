"""Which hand plays each note, taken from the video, plus the song's note corrections."""

from typing import Any

import numpy as np
import numpy.typing as npt
import pretty_midi

from . import video
from .song import Song, note_pitch

WINDOW = 0.12  # seconds after a note's onset in which to look for the finger on its key


def nearest_fingertip(
    units: npt.NDArray[np.float64], fps: float, song: Song, onset: float, pitch: int
) -> npt.NDArray[np.float64]:
    """Distance in key units from the key to each hand's nearest fingertip around the onset, as [left, right]."""
    first = min(max(video.frame_at(song, onset, fps), 0), len(units) - 1)
    last = min(max(video.frame_at(song, onset + WINDOW, fps), first + 1), len(units))
    tips = units[first:last][:, :, video.FINGERTIPS, 0]
    distances: npt.NDArray[np.float64] = np.abs(tips - video.key_unit(pitch)).min(axis=(0, 2))
    return distances


def _matches(note: Any, fix: dict[str, Any]) -> bool:
    return bool(note.pitch == note_pitch(fix["note"]) and abs(note.start - fix["time"]) < 0.02)


def assign(song: Song) -> tuple[int, int]:
    """Write the performed notes as two tracks, Right Hand and Left Hand, with the original timing.

    Corrections from song.toml apply first: [[corrections.drop]] removes a note,
    [[corrections.merge]] joins a note struck twice into its first strike.
    """
    midi = pretty_midi.PrettyMIDI(str(song.transcription))
    piano = midi.instruments[0]
    notes = sorted(piano.notes, key=lambda n: n.start)
    fixes = song.config.get("corrections", {})
    notes = [n for n in notes if not any(_matches(n, d) for d in fixes.get("drop", []))]
    for merge in fixes.get("merge", []):
        first, second = [
            n for n in notes if any(_matches(n, {"note": merge["note"], "time": t}) for t in merge["times"])
        ]
        first.end, first.velocity = second.end, max(first.velocity, second.velocity)
        notes.remove(second)

    units, fps = video.load(song)
    left: list[Any] = []
    right: list[Any] = []
    for n in notes:
        to_left, to_right = nearest_fingertip(units, fps, song, n.start, n.pitch)
        (left if to_left < to_right else right).append(n)
    out = pretty_midi.PrettyMIDI(resolution=midi.resolution)
    for name, part in (("Right Hand", right), ("Left Hand", left)):
        track = pretty_midi.Instrument(program=0, name=name)
        track.notes = part
        track.control_changes = list(piano.control_changes)
        out.instruments.append(track)
    out.write(str(song.performed_mid))
    return len(right), len(left)
