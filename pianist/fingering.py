"""Fingering: the fingers the video shows clearly, the song's pins, and PianoPlayer for the rest.

PianoPlayer keeps every finger already written in the score and fills in the
other notes so the fingering stays playable around them.
"""

import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import TypedDict

import mido
import numpy as np
import pretty_midi

from . import video
from .song import Song, note_name, note_pitch

EIGHTH = 240
BAR = 8
READ_FRAMES = 3  # frames from the onset on in which to read the finger
_STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_CIRCLED = str.maketrans("①②③④⑤", "12345")

NoteKey = tuple[int, int, str]  # eighth from the start, pitch, hand


class FingeringRow(TypedDict):
    """One note in fingering.json."""

    bar: int
    eighth: int
    hand: str
    note: str
    finger: int
    source: str


def _text(element: ET.Element, path: str) -> str:
    text = element.findtext(path)
    if text is None:
        raise ValueError(f"MusicXML element <{element.tag}> has no {path}")
    return text


def grid_notes(song: Song) -> list[NoteKey]:
    """(eighth, pitch, hand) of every note in <id>.mid, in time order."""
    notes: list[NoteKey] = []
    for track in mido.MidiFile(str(song.hands_mid)).tracks:
        if track.name not in ("Right Hand", "Left Hand"):
            continue
        now = 0
        for msg in track:
            now += msg.time
            if msg.type == "note_on" and msg.velocity:
                notes.append((now // EIGHTH, msg.note, track.name[0]))
    return sorted(notes)


def video_readings(song: Song) -> dict[NoteKey, tuple[int, float]]:
    """For each grid note: the finger nearest its key at the onset and its margin over the next fingertip.

    Returns {(eighth, pitch, hand): (finger, margin)}; notes before the video starts are left out.
    """
    units, fps = video.load(song)
    performed = sorted(
        (n.start, n.pitch, t.name[0])
        for t in pretty_midi.PrettyMIDI(str(song.performed_mid)).instruments
        for n in t.notes
    )
    by_note: defaultdict[tuple[int, str], list[float]] = defaultdict(list)
    for start, pitch, hand in performed:
        by_note[(pitch, hand)].append(start)
    seen: defaultdict[tuple[int, str], int] = defaultdict(int)
    readings: dict[NoteKey, tuple[int, float]] = {}
    for eighth, pitch, hand in grid_notes(song):
        start = by_note[(pitch, hand)][seen[(pitch, hand)]]
        seen[(pitch, hand)] += 1
        first = video.frame_at(song, start, fps)
        if first < 0:
            continue
        best: tuple[float, int, float] | None = None
        for f in range(first, min(first + READ_FRAMES, len(units))):
            distance = np.abs(units[f, 0 if hand == "L" else 1, video.FINGERTIPS, 0] - video.key_unit(pitch))
            order = np.argsort(distance)
            reading = (float(distance[order[0]]), int(order[0]) + 1, float(distance[order[1]] - distance[order[0]]))
            if best is None or reading[0] < best[0]:
                best = reading
        assert best is not None, "a note in the video is read on at least one frame"
        readings[(eighth, pitch, hand)] = (best[1], float(best[2]))
    return readings


def pins(song: Song, readings: dict[NoteKey, tuple[int, float]]) -> dict[NoteKey, int]:
    """Fingers fixed before PianoPlayer runs: clear video readings, then the song's own pins on top."""
    settings = song.config["fingering"]
    fixed = {key: finger for key, (finger, margin) in readings.items() if margin >= settings["clear_margin"]}
    for pin in settings.get("pins", []):
        fixed[((pin["bar"] - 1) * BAR + pin["eighth"], note_pitch(pin["note"]), pin["hand"])] = pin["finger"]
    return fixed


def _score_notes(root: ET.Element) -> Iterator[tuple[int, int, str, ET.Element]]:
    """Yield (eighth, pitch, hand, note element) for every struck note of a two-staff score.

    A note that continues a tie is not struck, so it is not yielded.
    """
    for measure in root.iter("measure"):
        bar = int(measure.get("number", "")) - 1
        position = {"1": 0, "2": 0}
        last: dict[str, int] = {}
        for note in measure.findall("note"):
            staff, chord = _text(note, "staff"), note.find("chord") is not None
            if note.find("pitch") is not None:
                pitch = (
                    12 * (int(_text(note, "pitch/octave")) + 1)
                    + _STEP[_text(note, "pitch/step")]
                    + int(note.findtext("pitch/alter") or 0)
                )
                eighth = last[staff] if chord else bar * BAR + position[staff]
                last[staff] = eighth
                if note.find("tie[@type='stop']") is None:
                    yield eighth, pitch, "R" if staff == "1" else "L", note
            if not chord:
                position[staff] += int(_text(note, "duration"))


def fingering(song: Song) -> tuple[int, int, int]:
    """Write fingering.json: the finger of every note and where it came from (video, pin or PianoPlayer)."""
    readings = video_readings(song)
    fixed = pins(song, readings)
    pinned_by_song = {key for key in fixed} - {
        k for k, (f, m) in readings.items() if m >= song.config["fingering"]["clear_margin"]
    }
    tree = ET.parse(song.musicxml)
    for eighth, pitch, hand, note in _score_notes(tree.getroot()):
        finger = fixed.get((eighth, pitch, hand))
        if finger:
            notations = note.find("notations")
            if notations is None:
                notations = ET.SubElement(note, "notations")
            technical = notations.find("technical")
            if technical is None:
                technical = ET.SubElement(notations, "technical")
            ET.SubElement(technical, "fingering").text = str(finger)
    with tempfile.TemporaryDirectory() as tmp:
        pinned, filled = Path(tmp, "pinned.musicxml"), Path(tmp, "filled.musicxml")
        tree.write(pinned, encoding="UTF-8", xml_declaration=True)
        subprocess.run(
            [
                str(Path(sys.executable).with_name("pianoplayer")),
                str(pinned),
                "-o",
                str(filled),
                "--rstaff",
                "1",
                "--lstaff",
                "2",
                "-z",
                "--quiet",
            ],
            check=True,
            capture_output=True,
        )
        result = {
            (e, p, h): int((n.findall("./notations/technical/fingering")[-1].text or "").translate(_CIRCLED))
            for e, p, h, n in _score_notes(ET.parse(filled).getroot())
        }
    rows: list[FingeringRow] = []
    for (eighth, pitch, hand), finger in sorted(result.items()):
        key = (eighth, pitch, hand)
        source = "pin" if key in pinned_by_song else "video" if key in fixed else "pianoplayer"
        rows.append(
            {
                "bar": eighth // BAR + 1,
                "eighth": eighth % BAR,
                "hand": hand,
                "note": note_name(pitch),
                "finger": finger,
                "source": source,
            }
        )
    head = f'{{\n"title": {json.dumps(song.title)},\n"artist": {json.dumps(song.artist)},\n"notes": [\n'
    song.fingering.write_text(head + ",\n".join(json.dumps(r) for r in rows) + "\n]\n}\n")
    kept = sum(1 for key, f in fixed.items() if result.get(key) == f)
    return len(rows), len(fixed), kept
