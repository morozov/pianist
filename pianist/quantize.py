"""Write the two-hand transcription as clean 4/4 MIDI on an eighth-note grid.

Every note starts and ends on an eighth-note grid line and lasts until the same
hand plays again. Duplicate strikes of one key by one hand on one grid line are
merged. The music is written as composed, not as performed: one steady tempo,
slowed only for a bar the player holds, and one velocity for every note.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Any

import mido
import numpy as np
import numpy.typing as npt
import pretty_midi

from .grid import track
from .song import Song

PPQ = 480
EIGHTH = PPQ // 2
BAR = 8
PEDAL_DELAY = PPQ // 4
VELOCITY = 80
HELD_RATIO = 1.3  # a bar this much longer than usual is a held pause

# A performed note: start, end (seconds), pitch, velocity, hand ("L" or "R").
PerformedNote = tuple[float, float, int, int, str]
# A note on the grid: first eighth, eighth it stops at, pitch, velocity, hand.
GridNote = tuple[int, int, int, int, str]
PedalEvent = tuple[float, bool]  # time in seconds, pedal down


def load(path: str) -> tuple[list[PerformedNote], list[PedalEvent]]:
    midi = pretty_midi.PrettyMIDI(path)
    notes: list[PerformedNote] = []
    for inst in midi.instruments:
        hand = "R" if inst.name.startswith("Right") else "L"
        notes += [(n.start, n.end, n.pitch, n.velocity, hand) for n in inst.notes]
    pedal = sorted((c.time, c.value >= 64) for c in midi.instruments[0].control_changes if c.number == 64)
    return notes, pedal


def bar_aligned_grid(
    onsets: Iterable[float],
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.int_], Callable[[npt.NDArray[Any]], npt.NDArray[np.float64]]]:
    """Grid index per onset, with any held pause rounded to whole bars."""
    times, idx, at = track(onsets)
    shift = np.zeros_like(idx)
    held: list[tuple[Any, Any, Any, Any]] = []
    uniq = np.unique(idx)
    for a, b in zip(uniq[:-1], uniq[1:]):
        gap = b - a
        if gap > 4:
            bars = max(1, round(gap / BAR))
            delta = bars * BAR - gap
            shift[idx >= b] += delta
            held.append((a + shift[idx == a][0], a + shift[idx == a][0] + bars * BAR, a, b))
    new_idx = idx + shift

    def time_of(k: npt.NDArray[Any]) -> npt.NDArray[np.float64]:
        ks = np.asarray(k, float)
        out = np.empty_like(ks)
        for i, kk in np.ndenumerate(ks):
            orig = kk
            for start, end, oa, ob in held:
                if start <= kk <= end:
                    orig = oa + (kk - start) / (end - start) * (ob - oa)
                    break
                if kk > end:
                    orig = kk - (end - start) + (ob - oa)
            out[i] = at(orig)
        return out

    return times, new_idx, time_of


def quantize(
    notes: list[PerformedNote], pedal: list[PedalEvent]
) -> tuple[list[GridNote], list[list[int]], npt.NDArray[np.float64], int]:
    onsets, idx, time_of = bar_aligned_grid({round(n[0], 3) for n in notes})
    grid_of = {round(float(t), 3): int(k) for t, k in zip(onsets, idx)}
    first = min(grid_of.values())
    cells: dict[tuple[str, int, int], int] = {}
    for start, end, pitch, vel, hand in notes:
        k = grid_of[round(start, 3)] - first
        key = (hand, pitch, k)
        cells[key] = max(cells.get(key, 0), vel)
    by_hand = defaultdict(set)
    for hand, _, k in cells:
        by_hand[hand].add(k)
    last = max(k for _, _, k in cells)
    end_bar = (last // BAR + 1) * BAR
    # Lengths match the score. The right hand is written as struck: one eighth,
    # or the whole bar when it is the bar's only right-hand note. The left hand
    # is written as held: until its next note, never past the barline. No note
    # is held through a later strike of the same key by either hand; the pedal
    # carries the sound.
    strikes = defaultdict(set)
    for _, pitch, k in cells:
        strikes[pitch].add(k)
    out = []
    for (hand, pitch, k), vel in sorted(cells.items(), key=lambda c: (c[0][2], c[0][1])):
        bar_end = (k // BAR + 1) * BAR
        if hand == "R":
            alone = not [x for x in by_hand["R"] if x != k and x // BAR == k // BAR]
            stop = bar_end if alone else k + 1
        else:
            later = [x for x in by_hand[hand] if x > k]
            stop = min([bar_end] + later)
        stop = min([stop] + [x for x in strikes[pitch] if x > k])
        out.append((k, stop, pitch, vel, hand))
    grid_times = time_of(np.arange(first, first + end_bar + 1))

    def nearest(t: float) -> int:
        return int(np.argmin(np.abs(grid_times - t)))

    spans: list[list[int]] = []
    down = None
    for t, is_down in pedal:
        if is_down and down is None:
            down = nearest(t)
        elif not is_down and down is not None:
            up = nearest(t)
            if up > down:
                spans.append([down, up])
            down = None
    merged: list[list[int]] = []
    for s in spans:
        if merged and s[0] <= merged[-1][1] and s[0] < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], s[1])
        else:
            merged.append(s)
    return out, merged, grid_times, end_bar


def write(
    path: str,
    notes: list[GridNote],
    pedal: list[list[int]],
    grid_times: npt.NDArray[np.float64],
    end_bar: int,
    tracks: list[tuple[str, str]],
    title: str,
    artist: str,
    key: str,
    bpm: float,
) -> None:
    mid = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    conductor = mido.MidiTrack()
    conductor.append(mido.MetaMessage("track_name", name=title, time=0))
    conductor.append(mido.MetaMessage("text", text=f"Composer: {artist}", time=0))
    conductor.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0))
    conductor.append(mido.MetaMessage("key_signature", key=key, time=0))
    steady = mido.bpm2tempo(bpm)
    lengths = [grid_times[b + BAR] - grid_times[b] for b in range(0, end_bar, BAR)]
    usual = float(np.median(lengths))
    conductor.append(mido.MetaMessage("set_tempo", tempo=steady, time=0))
    now, current = 0, steady
    for i, seconds in enumerate(lengths):
        wanted = int(round(seconds / 4 * 1e6)) if seconds > HELD_RATIO * usual else steady
        if wanted != current:
            conductor.append(mido.MetaMessage("set_tempo", tempo=wanted, time=i * BAR * EIGHTH - now))
            now, current = i * BAR * EIGHTH, wanted
    conductor.append(mido.MetaMessage("end_of_track", time=end_bar * EIGHTH - now))
    mid.tracks.append(conductor)
    for channel, (name, hands) in enumerate(tracks):
        events = []
        for k, stop, pitch, vel, hand in notes:
            if hand in hands:
                events.append((stop * EIGHTH, 0, mido.Message("note_off", note=pitch, velocity=0, channel=channel)))
                events.append((k * EIGHTH, 2, mido.Message("note_on", note=pitch, velocity=VELOCITY, channel=channel)))
        for down, up in pedal:
            events.append((up * EIGHTH, 1, mido.Message("control_change", control=64, value=0, channel=channel)))
            tick = down * EIGHTH + (PEDAL_DELAY if any(u == down for _, u in pedal) else 0)
            events.append((tick, 1, mido.Message("control_change", control=64, value=127, channel=channel)))
        events.sort(key=lambda e: (e[0], e[1]))
        tr = mido.MidiTrack()
        tr.append(mido.MetaMessage("track_name", name=name, time=0))
        tr.append(mido.Message("program_change", program=0, channel=channel, time=0))
        now = 0
        for tick, _, msg in events:
            tr.append(msg.copy(time=tick - now))
            now = tick
        mid.tracks.append(tr)
    mid.save(path)


def quantize_song(song: Song) -> tuple[int, int, int]:
    """Write <id>.mid (one track per hand) and <id>-both-hands.mid from the performed notes."""
    notes, pedal = load(str(song.performed_mid))
    qnotes, qpedal, grid_times, end_bar = quantize(notes, pedal)
    score = (song.title, song.artist, song.config["score"]["key"], song.config["score"]["bpm"])
    write(str(song.hands_mid), qnotes, qpedal, grid_times, end_bar, [("Right Hand", "R"), ("Left Hand", "L")], *score)
    write(str(song.both_hands_mid), qnotes, qpedal, grid_times, end_bar, [("Both Hands", "RL")], *score)
    return len(qnotes), end_bar // BAR, len(qpedal)
