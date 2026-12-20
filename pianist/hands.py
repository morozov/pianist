"""Which hand plays each note, plus the song's note corrections.

A song with a performance video takes each note's hand from the video. A song
taken from a recording alone has its hands split by reach.
"""

from typing import Any

import numpy as np
import numpy.typing as npt
import pretty_midi

from .song import Song, note_pitch

WINDOW = 0.12  # seconds after a note's onset in which to look for the finger on its key
CHORD = 0.04  # seconds within which notes count as struck together
REACH = 12  # semitones one hand covers at once, lowest to highest key
START = {"L": 48.0, "R": 67.0}  # where each hand is taken to sit before its first note: C3 and G4
BASS = 48  # notes below C3 are the bass, which the left hand plays
TOP = 64  # the highest note the left hand takes by choice: E4
CEILING = 69  # the highest note the left hand takes when the right hand has no room for it: A4
ADDED = 80  # the velocity of a note a correction adds
BUSY = 24.0  # the cost of giving a note to a busy hand, in semitones of hand movement
STRETCH = 100.0  # the cost of a hand leaving the octave it just played in, in the same units


def nearest_fingertip(
    units: npt.NDArray[np.float64], fps: float, song: Song, onset: float, pitch: int
) -> npt.NDArray[np.float64]:
    """Distance in key units from the key to each hand's nearest fingertip around the onset, as [left, right]."""
    from . import video

    first = min(max(video.frame_at(song, onset, fps), 0), len(units) - 1)
    last = min(max(video.frame_at(song, onset + WINDOW, fps), first + 1), len(units))
    tips = units[first:last][:, :, video.FINGERTIPS, 0]
    distances: npt.NDArray[np.float64] = np.abs(tips - video.key_unit(pitch)).min(axis=(0, 2))
    return distances


def split_by_reach(
    notes: list[Any], quick: float, hold: float, bar: float, together: float = CHORD
) -> tuple[list[Any], list[Any]]:
    """Split notes into (left, right) by reach, chord by chord: notes struck within `together` seconds.

    Each chord is cut at one pitch: the notes below the cut go to the left hand,
    the rest to the right. A cut counts only if each hand stays within REACH.
    The bass, every note below BASS, goes to the left hand, and no note above
    CEILING does; a left-hand note above TOP counts as a stretch.
    Of those cuts, the one that moves the hands least from where they last
    played wins, and a left hand that leaves REACH of the lowest note it played
    in the last `bar` seconds counts as a stretch. A hand that struck less than `quick` seconds before
    counts as busy, so a note it could only reach in a hurry goes to the other
    hand when that hand can take it. A hand that struck less than `hold`
    seconds before keeps its notes within REACH of what it struck, unless no
    cut allows that. A right hand whose notes would sit more than REACH from
    the next chord, which only it can play and which comes within `quick`
    seconds, counts as a stretch too: it would have to jump back at once.
    """
    chords: list[list[Any]] = []
    for n in sorted(notes, key=lambda n: (n.start, n.pitch)):
        if chords and n.start - chords[-1][0].start < together:
            chords[-1].append(n)
        else:
            chords.append([n])
    left: list[Any] = []
    right: list[Any] = []
    at = dict(START)
    last = {"L": -1.0, "R": -1.0}
    struck: dict[str, list[int]] = {"L": [], "R": []}
    for i, chord in enumerate(chords):
        chord.sort(key=lambda n: n.pitch)
        now = chord[0].start
        after = chords[i + 1] if i + 1 < len(chords) and chords[i + 1][0].start - now < quick else []
        right_next = [n.pitch for n in after] if after and min(n.pitch for n in after) > TOP else []
        recent = [n.pitch for n in left if now - n.start < bar]
        ceiling = min(recent) + REACH if recent else 127

        def cost(cut: int) -> float:
            parts = {"L": chord[:cut], "R": chord[cut:]}
            if any(p and p[-1].pitch - p[0].pitch > REACH for p in parts.values()):
                return float("inf")
            if parts["R"] and parts["R"][0].pitch < BASS or parts["L"] and parts["L"][-1].pitch > CEILING:
                return float("inf")
            total = STRETCH if parts["L"] and parts["L"][-1].pitch > TOP else 0.0
            # The left hand leaving the octave of its bass is one stretch, however both tests below see it.
            left_jump = bool(parts["L"]) and parts["L"][-1].pitch > ceiling
            for hand, p in parts.items():
                if not p:
                    continue
                pitches = [n.pitch for n in p]
                total += abs(float(np.mean(pitches)) - at[hand])
                total += BUSY if now - last[hand] < quick else 0
                held = pitches + struck[hand] if now - last[hand] < hold else pitches
                left_jump = left_jump or hand == "L" and max(held) - min(held) > REACH
                total += STRETCH if hand == "R" and max(held) - min(held) > REACH else 0
                if hand == "R" and right_next and abs(float(np.mean(right_next)) - float(np.mean(pitches))) > REACH:
                    total += STRETCH
            return total + (STRETCH if left_jump else 0)

        costs = [cost(c) for c in range(len(chord) + 1)]
        cut = int(np.argmin(costs)) if min(costs) < float("inf") else sum(n.pitch < BASS for n in chord)
        for hand, part, out in (("L", chord[:cut], left), ("R", chord[cut:], right)):
            if part:
                at[hand], last[hand] = float(np.mean([n.pitch for n in part])), now
                struck[hand] = [n.pitch for n in part]
                out.extend(part)
    return thumb_over(left, right, hold, together)


def thumb_over(left: list[Any], right: list[Any], hold: float, together: float = CHORD) -> tuple[list[Any], list[Any]]:
    """Give the left hand the lowest note of each stretch the right hand can't span.

    A stretch is a right-hand note whose neighbors within `hold` seconds span more
    than REACH with it. The note moves only if it is the lowest of the stretch
    and the left hand's notes within `hold` seconds stay within REACH of it,
    and not when it is the lower note of an octave.
    """
    for n in list(right):
        near = [m.pitch for m in right if abs(m.start - n.start) < hold]
        if max(near) - min(near) <= REACH or n.pitch != min(near):
            continue
        held = [m.pitch for m in left if abs(m.start - n.start) < hold] + [n.pitch]
        octave = any(abs(m.start - n.start) < together and m.pitch == n.pitch + REACH for m in right)
        if max(held) - min(held) <= REACH and n.pitch <= TOP and not octave:
            right.remove(n)
            later = [i for i, m in enumerate(left) if m.start > n.start]
            left.insert(later[0] if later else len(left), n)
    return left, right


def on_grid(song: Song, notes: list[Any]) -> list[Any]:
    """Keep the notes that fall on the recording's steady grid, within the bars published so far.

    A note is dropped when it is quieter than `min_velocity`, when it sounds
    for less than `min_length` seconds, if the recording sets one, when it
    starts more than `max_offset` seconds off a grid step, or when it starts
    after the last bar that [score] bars publishes.
    """
    from .quantize import position, step_time

    recording, stretches = song.config["recording"], song.stretches
    bars = song.config["score"].get("bars")
    kept = []
    for n in notes:
        k = round(position(n.start, stretches))
        if n.velocity < recording["min_velocity"] or abs(n.start - step_time(k, stretches)) > recording["max_offset"]:
            continue
        if n.end - n.start < recording.get("min_length", 0):
            continue
        if k < 0 or (bars is not None and k >= bars * song.grid):
            continue
        kept.append(n)
    return kept


def split_at(song: Song, left: list[Any], right: list[Any]) -> tuple[list[Any], list[Any]]:
    """In the bars each [[score.hands]] names, give the right hand every note from its `right_from` up.

    The left hand gets the rest of the notes in those bars. Where one hand's notes on a
    step span more than REACH, its outer notes go to the other hand. Each [[score.hands]]
    names its bars from `first` to `last`, counted from 1.
    """
    from .quantize import position

    ranges = [
        (int(h["first"]), int(h["last"]), note_pitch(h["right_from"])) for h in song.config["score"].get("hands", [])
    ]
    if not ranges:
        return left, right
    stretches = song.stretches
    out: dict[str, list[Any]] = {"L": [], "R": []}
    chords: dict[tuple[int, str], list[Any]] = {}
    for hand, notes in (("L", left), ("R", right)):
        for n in notes:
            step = round(position(n.start, stretches))
            split = next((pitch for first, last, pitch in ranges if first <= step // song.grid + 1 <= last), None)
            if split is None:
                out[hand].append(n)
            else:
                chords.setdefault((step, "R" if n.pitch >= split else "L"), []).append(n)
    # A chord one hand cannot span gives its outer notes to the other hand: the left hand's top, the right's bottom.
    for (_, hand), chord in chords.items():
        chord.sort(key=lambda n: n.pitch)
        while chord[-1].pitch - chord[0].pitch > REACH:
            out["R" if hand == "L" else "L"].append(chord.pop() if hand == "L" else chord.pop(0))
        out[hand] += chord
    return sorted(out["L"], key=lambda n: (n.start, n.pitch)), sorted(out["R"], key=lambda n: (n.start, n.pitch))


def sheet_step(song: Song, fix: dict[str, Any]) -> int:
    """The grid step of a correction's place on the sheet: `bar`, `beat` and `sixteenth`, each from 1."""
    sixteenths = int((fix["bar"] - 1) * 16 + (fix["beat"] - 1) * 4 + fix.get("sixteenth", 1) - 1)
    per_step = 16 // int(song.grid)
    if sixteenths % per_step:
        raise ValueError(f"{fix}: the song's grid has no step at that sixteenth")
    return sixteenths // per_step


def _grid(song: Song, notes: list[Any]) -> Any:
    from .quantize import bar_aligned_grid, steady_grid

    onsets = {round(n.start, 3) for n in notes}
    if song.has_video:
        return bar_aligned_grid(onsets, song.grid)
    return steady_grid(onsets, song.stretches)


def assign(song: Song) -> tuple[int, int]:
    """Write the performed notes as two tracks, Right Hand and Left Hand, with the original timing.

    Corrections from song.toml apply first, each naming a note and its place on
    the sheet: [[corrections.drop]] removes the note struck there,
    [[corrections.merge]] joins the next strike of the note into the one there, and
    [[corrections.add]] strikes a note the transcription missed.
    [[corrections.release]] gives the note struck there at most `sixteenths`
    sixteenths; the score applies it.
    """
    midi = pretty_midi.PrettyMIDI(str(song.transcription))
    piano = midi.instruments[0]
    notes = sorted(piano.notes, key=lambda n: (n.start, n.pitch))
    fixes = song.config.get("corrections", {})
    times, idx, time_of = _grid(song, notes)
    step_of = dict(zip(times.tolist(), idx.tolist(), strict=True))

    def at(fix: dict[str, Any]) -> list[Any]:
        pitch, step = note_pitch(fix["note"]), sheet_step(song, fix)
        return [n for n in notes if n.pitch == pitch and step_of[round(n.start, 3)] == step]

    for drop in fixes.get("drop", []):
        for n in at(drop):
            notes.remove(n)
    for merge in fixes.get("merge", []):
        (first,) = at(merge)
        second = min((n for n in notes if n.pitch == first.pitch and n.start > first.start), key=lambda n: n.start)
        first.end, first.velocity = second.end, max(first.velocity, second.velocity)
        notes.remove(second)
    for add in fixes.get("add", []):
        start = float(time_of(np.array([sheet_step(song, add)]))[0])
        notes.append(pretty_midi.Note(velocity=ADDED, pitch=note_pitch(add["note"]), start=start, end=start + 0.2))
    notes.sort(key=lambda n: (n.start, n.pitch))

    if song.has_video:
        from . import video

        units, fps = video.load(song)
        left: list[Any] = []
        right: list[Any] = []
        for n in notes:
            to_left, to_right = nearest_fingertip(units, fps, song, n.start, n.pitch)
            (left if to_left < to_right else right).append(n)
    else:
        from .quantize import stretch_of

        left, right = [], []
        kept, stretches = on_grid(song, notes), song.stretches
        for s in stretches:
            beat = s.step * (song.grid // 4)
            part = [n for n in kept if stretch_of(n.start, stretches) == s]
            hands = split_by_reach(part, quick=1.5 * s.step, hold=beat, bar=4 * beat, together=s.step / 2)
            left += hands[0]
            right += hands[1]
        left, right = split_at(song, left, right)
    out = pretty_midi.PrettyMIDI(resolution=midi.resolution)
    for name, part in (("Right Hand", right), ("Left Hand", left)):
        track = pretty_midi.Instrument(program=0, name=name)
        track.notes = part
        track.control_changes = list(piano.control_changes)
        out.instruments.append(track)
    out.write(str(song.performed_mid))
    return len(right), len(left)
