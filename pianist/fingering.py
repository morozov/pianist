"""Fingering: the fingers a performance video shows clearly, the song's pins, and PianoPlayer for the rest.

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

READ_FRAMES = 3  # frames from the onset on in which to read the finger
_STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_CIRCLED = str.maketrans("①②③④⑤", "12345")
# PianoPlayer's command line, made to write its fingers on chords of every size.
# On its own it leaves every chord of four or more notes unfingered.
PIANOPLAYER = """
import pianoplayer.core as core
from pianoplayer.cli import main

annotate = core.annotate_part_with_fingering
core.annotate_part_with_fingering = lambda *a, **k: annotate(*a, **{**k, "skip_chords_with": 6})
main()
"""

NoteKey = tuple[int, int, str]  # grid step from the start, pitch, hand


class FingeringRow(TypedDict):
    """One note in fingering.json."""

    bar: int
    step: int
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
    """(step, pitch, hand) of every note in <id>.mid, in time order."""
    midi = mido.MidiFile(str(song.hands_mid))
    step = midi.ticks_per_beat * 4 // song.grid
    notes: list[NoteKey] = []
    for track in midi.tracks:
        if track.name not in ("Right Hand", "Left Hand"):
            continue
        now = 0
        for msg in track:
            now += msg.time
            if msg.type == "note_on" and msg.velocity:
                notes.append((now // step, msg.note, track.name[0]))
    return sorted(notes)


def video_readings(song: Song) -> dict[NoteKey, tuple[int, float]]:
    """For each grid note: the finger nearest its key at the onset and its margin over the next fingertip.

    Returns {(step, pitch, hand): (finger, margin)}; notes before the video starts are left out,
    and a song without a video has no readings.
    """
    if not song.has_video:
        return {}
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
    for step, pitch, hand in grid_notes(song):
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
        readings[(step, pitch, hand)] = (best[1], float(best[2]))
    return readings


def pins(song: Song, readings: dict[NoteKey, tuple[int, float]]) -> dict[NoteKey, int]:
    """Fingers fixed before PianoPlayer runs: clear video readings, then the song's own pins on top."""
    settings = song.config.get("fingering", {})
    fixed = {key: finger for key, (finger, margin) in readings.items() if margin >= settings["clear_margin"]}
    for pin in settings.get("pins", []):
        fixed[((pin["bar"] - 1) * song.grid + pin["step"], note_pitch(pin["note"]), pin["hand"])] = pin["finger"]
    return fixed


def _score_notes(root: ET.Element, bar: int = 8) -> Iterator[tuple[int, int, str, ET.Element]]:
    """Yield (step, pitch, hand, note element) for every struck note of a two-staff score with `bar` steps per bar.

    A note's hand is its staff's, and its step counts from the start of its bar within its voice.
    A note that continues a tie is not struck, so it is not yielded.
    """
    for measure in root.iter("measure"):
        number = int(measure.get("number", "")) - 1
        position: dict[str, int] = {}
        last: dict[str, int] = {}
        for note in measure.findall("note"):
            staff, voice, chord = _text(note, "staff"), _text(note, "voice"), note.find("chord") is not None
            if note.find("pitch") is not None:
                pitch = (
                    12 * (int(_text(note, "pitch/octave")) + 1)
                    + _STEP[_text(note, "pitch/step")]
                    + int(note.findtext("pitch/alter") or 0)
                )
                step = last[voice] if chord else number * bar + position.get(voice, 0)
                last[voice] = step
                if note.find("tie[@type='stop']") is None:
                    yield step, pitch, "R" if staff == "1" else "L", note
            if not chord:
                position[voice] = position.get(voice, 0) + int(_text(note, "duration"))


def unfingered_chords(
    fingers: dict[tuple[int, int, str], int], fixed: set[tuple[int, int, str]]
) -> set[tuple[int, int, str]]:
    """The notes to finger by chord: every note, except the fixed ones, of a chord with a note left at finger 0.

    The whole chord is refingered, so no finger plays two of its keys.
    """
    partial = {(step, hand) for (step, _, hand), finger in fingers.items() if not finger}
    return {key for key in fingers if (key[0], key[2]) in partial and key not in fixed}


def chord_fingers(
    notes: set[tuple[int, int, str]], fingered: dict[tuple[int, int, str], int]
) -> dict[tuple[int, int, str], int]:
    """Fingers for notes PianoPlayer leaves unfingered, keyed like the notes.

    The notes of one hand on one step are a chord: the thumb takes its note
    nearest the other hand, the little finger the note farthest from it, and
    the notes between take fingers by their distance from the thumb's note,
    each a finger further from the thumb than the note before.
    A lone note takes the finger of the nearest fingered strike of its pitch
    in the same hand, or the thumb if there is none.
    """
    chords: dict[tuple[int, str], list[int]] = {}
    for step, pitch, hand in notes:
        chords.setdefault((step, hand), []).append(pitch)
    fingers: dict[tuple[int, int, str], int] = {}
    for (step, hand), pitches in chords.items():
        pitches.sort(reverse=hand == "L")
        if len(pitches) == 1:
            fingers[step, pitches[0], hand] = _nearest(step, pitches[0], hand, fingered)
            continue
        span = abs(pitches[-1] - pitches[0]) or 1
        last = 0
        for i, pitch in enumerate(pitches):
            by_reach = 1 + round(4 * abs(pitch - pitches[0]) / span)
            last = min(max(by_reach, last + 1), 5 - (len(pitches) - 1 - i))
            fingers[step, pitch, hand] = last
    return fingers


def _nearest(step: int, pitch: int, hand: str, fingered: dict[tuple[int, int, str], int]) -> int:
    same = [(abs(s - step), f) for (s, p, h), f in fingered.items() if p == pitch and h == hand and f]
    return min(same)[1] if same else 1


def repeat_fingers(
    fingers: dict[tuple[int, int, str], int], fixed: set[tuple[int, int, str]], grid: int
) -> dict[tuple[int, int, str], int]:
    """Fingers that make every repeat of a hand's figure play like its first occurrence, keyed like the notes.

    A hand's figure in a bar is its sequence of chords, with a chord struck again
    right after itself counted once: so a key the hand strikes again keeps its
    finger. A later bar repeats an earlier figure when it has as many chords and
    each shares a note with the earlier one in its place; its shared notes then
    take the earlier bar's fingers. A note in `fixed` keeps its own finger, and so
    does a chord the copied fingers would give one finger twice.
    """
    bars: dict[tuple[int, str], dict[int, list[int]]] = {}
    for step, pitch, hand in fingers:
        bars.setdefault((step // grid, hand), {}).setdefault(step, []).append(pitch)
    firsts: list[tuple[str, list[tuple[int, ...]], dict[tuple[int, int], int]]] = []
    out: dict[tuple[int, int, str], int] = {}
    for (_, hand), chords in sorted(bars.items()):
        figure: list[tuple[int, ...]] = []
        place: dict[int, int] = {}
        for step in sorted(chords):
            chord = tuple(sorted(chords[step]))
            if not figure or figure[-1] != chord:
                figure.append(chord)
            place[step] = len(figure) - 1
        own = {
            (place[step], pitch): fingers[step, pitch, hand]
            for step in sorted(chords, reverse=True)
            for pitch in chords[step]
        }
        template = next(
            (
                t
                for h, f, t in firsts
                if h == hand and len(f) == len(figure) and all(set(a) & set(b) for a, b in zip(f, figure))
            ),
            None,
        )
        if template is None:
            firsts.append((hand, figure, own))
            template = own
        for step, pitches in chords.items():
            new = {p: template.get((place[step], p), fingers[step, p, hand]) for p in pitches}
            for p in pitches:
                if (step, p, hand) in fixed:
                    new[p] = fingers[step, p, hand]
            if len(set(new.values())) < len(new):
                new = {
                    p: own[place[step], p] if (step, p, hand) not in fixed else fingers[step, p, hand] for p in pitches
                }
            for p, f in new.items():
                if f != fingers[step, p, hand]:
                    out[step, p, hand] = f
    return out


def fingering(song: Song) -> tuple[int, int, int]:
    """Write fingering.json: the finger of every note and where it came from.

    The source is the video, a pin, PianoPlayer, the chord rule for notes PianoPlayer leaves
    unfingered, or "repeat" for a note that plays like the first occurrence of its hand's figure.
    """
    readings = video_readings(song)
    fixed = pins(song, readings)
    pinned_by_song = {key for key in fixed} - {
        k for k, (f, m) in readings.items() if m >= song.config["fingering"]["clear_margin"]
    }
    tree = ET.parse(song.musicxml)
    for step, pitch, hand, note in _score_notes(tree.getroot(), song.grid):
        finger = fixed.get((step, pitch, hand))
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
                sys.executable,
                "-c",
                PIANOPLAYER,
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
            (e, p, h): int((marks[-1].text or "").translate(_CIRCLED)) if marks else 0
            for e, p, h, n in _score_notes(ET.parse(filled).getroot(), song.grid)
            for marks in [n.findall("./notations/technical/fingering")]
        }
    unplaced = unfingered_chords(result, set(fixed))
    result |= chord_fingers(unplaced, result)
    repeated = repeat_fingers(result, set(fixed), song.grid)
    result |= repeated
    rows: list[FingeringRow] = []
    for (step, pitch, hand), finger in sorted(result.items()):
        key = (step, pitch, hand)
        source = (
            "pin"
            if key in pinned_by_song
            else "video"
            if key in fixed
            else "repeat"
            if key in repeated
            else "chord"
            if key in unplaced
            else "pianoplayer"
        )
        rows.append(
            {
                "bar": step // song.grid + 1,
                "step": step % song.grid,
                "hand": hand,
                "note": note_name(pitch),
                "finger": finger,
                "source": source,
            }
        )
    head = (
        f'{{\n"title": {json.dumps(song.title)},\n"artist": {json.dumps(song.artist)},\n'
        f'"grid": {song.grid},\n"notes": [\n'
    )
    song.fingering.write_text(head + ",\n".join(json.dumps(r) for r in rows) + "\n]\n}\n")
    kept = sum(1 for key, f in fixed.items() if result.get(key) == f)
    return len(rows), len(fixed), kept
