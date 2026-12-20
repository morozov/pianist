"""song.json: everything the player draws and plays for one song."""

import json
from dataclasses import dataclass
from typing import Any, TypedDict

import pretty_midi

from .engrave import fifths, key_name
from .song import Song, note_pitch

MAX_SPAN = 12  # semitones a hand position may cover, lowest to highest key

# One note as the player reads it: start, end (seconds), pitch, velocity, hand ("L" or "R"), finger.
NoteRow = tuple[float, float, int, int, str, int]


class Position(TypedDict):
    """Where one hand sits from t0 to t1: the finger on each key, keyed by MIDI pitch as text."""

    h: str
    t0: float
    t1: float
    keys: dict[str, int]


@dataclass
class _Group:
    keys: dict[int, int]
    first: float
    last: float


def playable(keys: dict[int, int], hand: str) -> bool:
    """True when a hand can hold these keys at once: fingers in order across the keys and a span within reach."""
    pitches = sorted(keys)
    fingers = [keys[p] for p in pitches]
    in_order = fingers == sorted(fingers) if hand == "R" else fingers == sorted(fingers, reverse=True)
    return in_order and len(set(fingers)) == len(fingers) and pitches[-1] - pitches[0] <= MAX_SPAN


def hand_positions(notes: list[NoteRow], bar_seconds: float, end: float) -> list[Position]:
    """Group each hand's notes into positions: stretches where every finger keeps one key.

    A position ends when a finger has to move to another key, when the keys stop
    being playable at once, or when a key the position has not used yet comes
    after the position's first bar. The keyboard switches halfway between the
    last note of one position and the first note of the next.
    """
    positions: list[Position] = []
    for hand in "LR":
        held = sorted((n[0], n[2], n[5]) for n in notes if n[4] == hand)
        groups: list[_Group] = []
        current: _Group | None = None
        for start, pitch, finger in held:
            if current is not None:
                keys = dict(current.keys)
                moved = keys.get(pitch, finger) != finger
                keys[pitch] = finger
                late = pitch not in current.keys and start - current.first >= bar_seconds - 1e-3
                if not moved and not late and playable(keys, hand):
                    current.keys, current.last = keys, start
                    continue
            current = _Group({pitch: finger}, start, start)
            groups.append(current)
        for i, g in enumerate(groups):
            t0: float = 0 if i == 0 else (groups[i - 1].last + g.first) / 2
            t1 = end if i == len(groups) - 1 else (g.last + groups[i + 1].first) / 2
            positions.append(
                {"h": hand, "t0": round(t0, 3), "t1": round(t1, 3), "keys": {str(p): f for p, f in g.keys.items()}}
            )
    return positions


def write(song: Song) -> tuple[int, int]:
    """Write song.json from <id>.mid and fingering.json.

    Each chord is a row: its time in seconds, its roman numeral, its chord symbol
    and the beat of its bar it starts on.
    """
    midi = pretty_midi.PrettyMIDI(str(song.hands_mid))
    lead = song.config["player"]["recording_lead_in"]
    fingers = {
        ((r["bar"] - 1) * song.grid + r["step"], note_pitch(r["note"]), r["hand"]): r["finger"]
        for r in json.loads(song.fingering.read_text())["notes"]
    }
    notes: list[NoteRow] = []
    for track in midi.instruments:
        hand = track.name[0]
        for n in track.notes:
            step = midi.time_to_tick(n.start) // (midi.resolution * 4 // song.grid)
            notes.append(
                (
                    round(n.start + lead, 3),
                    round(n.end + lead, 3),
                    n.pitch,
                    n.velocity,
                    hand,
                    fingers[(step, n.pitch, hand)],
                )
            )
    notes.sort()
    pedal: list[list[float]] = []
    down: float | None = None
    for c in sorted(midi.instruments[0].control_changes, key=lambda c: c.time):
        if c.number != 64:
            continue
        if c.value >= 64 and down is None:
            down = c.time
        elif c.value < 64 and down is not None:
            pedal.append([round(down + lead, 3), round(c.time + lead, 3)])
            down = None
    bars = [round(float(b) + lead, 3) for b in midi.get_downbeats()]
    per_step = midi.resolution * 4 // song.grid
    chords = [
        [
            round(midi.tick_to_time(c.step * per_step) + lead, 3),
            c.numeral,
            c.symbol,
            c.step % song.grid // (song.grid // 4) + 1,
        ]
        for c in song.chords
    ]
    key = song.config["score"]["key"]
    end = max(n[1] for n in notes)
    data: dict[str, Any] = {
        "title": song.title,
        "artist": song.artist,
        "subtitle": song.config["song"]["subtitle"],
        "bpm": song.config["score"]["bpm"],
        "key": key_name(key),
        "flats": fifths(key) < 0,
        "chords": chords,
        "notes": notes,
        "pedal": pedal,
        "duration": round(end + 1.0, 1),
        "beats": [round(float(b) + lead, 3) for b in midi.get_beats()],
        "bars": bars,
        "positions": hand_positions(notes, 4 * 60 / song.config["score"]["bpm"], end),
    }
    song.song_json.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    return len(notes), len(data["positions"])
