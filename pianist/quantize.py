"""Write the two-hand transcription as clean 4/4 MIDI on the song's grid.

Every note starts and ends on a grid step: an eighth or a sixteenth, as the
song's grid sets. Duplicate strikes of one key by one hand on one step are
merged. The music is written as composed, not as performed: one steady tempo,
slowed only for a bar the player holds, and one velocity for every note.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from typing import Any

import mido
import numpy as np
import numpy.typing as npt
import pretty_midi

from .grid import track
from .song import Song, Stretch, note_pitch

PPQ = 480
PEDAL_DELAY = PPQ // 4
VELOCITY = 80
HELD_RATIO = 1.3  # a bar this much longer than usual is a held pause

# A performed note: start, end (seconds), pitch, velocity, hand ("L" or "R").
PerformedNote = tuple[float, float, int, int, str]
# A note on the grid: first step, step it stops at, pitch, velocity, hand.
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


Grid = tuple[npt.NDArray[np.float64], npt.NDArray[np.int_], Callable[[npt.NDArray[Any]], npt.NDArray[np.float64]]]


def stretch_of(t: float, stretches: Sequence[Stretch]) -> Stretch:
    """The stretch an onset at `t` seconds belongs to.

    A stretch takes the onsets from halfway between the last step before it and its own first step.
    """
    chosen = stretches[0]
    for before, s in zip(stretches, stretches[1:]):
        last = before.start + (s.first - 1 - before.first) * before.step
        if t >= (last + s.start) / 2:
            chosen = s
    return chosen


def position(t: float, stretches: Sequence[Stretch]) -> float:
    """The grid step at `t` seconds, as a fraction: whole at each step's start."""
    s = stretch_of(t, stretches)
    return s.first + (t - s.start) / s.step


def step_time(k: float, stretches: Sequence[Stretch]) -> float:
    """The second at which grid step `k` starts, at the tempo of the stretch that holds it."""
    s = [s for s in stretches if k >= s.first][-1] if k >= stretches[0].first else stretches[0]
    return s.start + (k - s.first) * s.step


def steady_grid(onsets: Iterable[float], stretches: Sequence[Stretch]) -> Grid:
    """Grid index per onset for a recording at exact tempos, each from the start of its stretch."""
    times = np.asarray(sorted(onsets), float)
    idx = np.array([round(position(t, stretches)) for t in times], int)

    def time_of(k: npt.NDArray[Any]) -> npt.NDArray[np.float64]:
        ks = np.asarray(k, float)
        out = np.empty_like(ks)
        for i, kk in np.ndenumerate(ks):
            out[i] = step_time(float(kk), stretches)
        return np.asarray(out, dtype=np.float64)

    return times, idx, time_of


def bar_aligned_grid(onsets: Iterable[float], bar: int) -> Grid:
    """Grid index per onset, tracked through the player's tempo drift, with any held pause rounded to whole bars."""
    times, idx, at = track(onsets)
    shift = np.zeros_like(idx)
    held: list[tuple[Any, Any, Any, Any]] = []
    uniq = np.unique(idx)
    for a, b in zip(uniq[:-1], uniq[1:]):
        gap = b - a
        if gap > bar // 2:
            bars = max(1, round(gap / bar))
            delta = bars * bar - gap
            shift[idx >= b] += delta
            held.append((a + shift[idx == a][0], a + shift[idx == a][0] + bars * bar, a, b))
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
    notes: list[PerformedNote],
    pedal: list[PedalEvent],
    grid: Grid,
    bar: int,
    held_hands: str,
    releases: dict[tuple[int, int], int] | None = None,
) -> tuple[list[GridNote], list[list[int]], npt.NDArray[np.float64], int]:
    """Place the notes and the pedal on the grid.

    `releases` maps a key and the grid step it is struck on to the most steps it sounds.
    """
    onsets, idx, time_of = grid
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
    end_bar = (last // bar + 1) * bar
    # Lengths match the score. A struck hand's note lasts one step, or the whole
    # bar when it is the hand's only note in the bar. A held hand's note lasts
    # until the hand's next note, never past the barline, or as long as a
    # release in the song sets. No note is held
    # through a later strike of the same key by either hand; the pedal carries
    # the sound.
    strikes = defaultdict(set)
    for _, pitch, k in cells:
        strikes[pitch].add(k)
    out = []
    for (hand, pitch, k), vel in sorted(cells.items(), key=lambda c: (c[0][2], c[0][1])):
        bar_end = (k // bar + 1) * bar
        if hand not in held_hands:
            alone = not [x for x in by_hand[hand] if x != k and x // bar == k // bar]
            stop = bar_end if alone else k + 1
        else:
            later = [x for x in by_hand[hand] if x > k]
            stop = min([bar_end] + later)
        stop = min([stop] + [x for x in strikes[pitch] if x > k])
        if (pitch, k + first) in (releases or {}):
            stop = min(stop, k + (releases or {})[pitch, k + first])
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
    bar: int,
    title: str,
    artist: str,
    key: str,
    tempos: dict[int, int],
    stretches: Iterable[int] = (),
) -> None:
    """Write the notes and pedal as MIDI at the score's tempos, `tempos` giving each by the bar it starts on.

    A bar the recording holds much longer than the usual bar at its tempo gets its own, slower
    tempo. Bars count as at one tempo from each score tempo change and from each bar in
    `stretches`, where the recording changes tempo.
    """
    mid = mido.MidiFile(type=1, ticks_per_beat=PPQ, charset="utf-8")
    conductor = mido.MidiTrack()
    conductor.append(mido.MetaMessage("track_name", name=title, time=0))
    conductor.append(mido.MetaMessage("text", text=f"Composer: {artist}", time=0))
    conductor.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0))
    conductor.append(mido.MetaMessage("key_signature", key=key, time=0))
    step = PPQ * 4 // bar
    lengths = [grid_times[b + bar] - grid_times[b] for b in range(0, end_bar, bar)]
    # A bar is held when it is much longer than the usual bar at its own tempo.
    starts = sorted({b for b in [*tempos, *stretches] if b < len(lengths)} | {0})
    usual = [0.0] * len(lengths)
    for first, last in zip(starts, starts[1:] + [len(lengths)]):
        usual[first:last] = [float(np.median(lengths[first:last]))] * (last - first)
    current = mido.bpm2tempo(tempos[0])
    conductor.append(mido.MetaMessage("set_tempo", tempo=current, time=0))
    now, steady = 0, current
    for i, seconds in enumerate(lengths):
        steady = mido.bpm2tempo(tempos[i]) if i in tempos else steady
        wanted = int(round(seconds / 4 * 1e6)) if seconds > HELD_RATIO * usual[i] else steady
        if wanted != current:
            conductor.append(mido.MetaMessage("set_tempo", tempo=wanted, time=i * bar * step - now))
            now, current = i * bar * step, wanted
    conductor.append(mido.MetaMessage("end_of_track", time=end_bar * step - now))
    mid.tracks.append(conductor)
    for channel, (name, hands) in enumerate(tracks):
        events = []
        for k, stop, pitch, vel, hand in notes:
            if hand in hands:
                events.append((stop * step, 0, mido.Message("note_off", note=pitch, velocity=0, channel=channel)))
                events.append((k * step, 2, mido.Message("note_on", note=pitch, velocity=VELOCITY, channel=channel)))
        for down, up in pedal:
            events.append((up * step, 1, mido.Message("control_change", control=64, value=0, channel=channel)))
            tick = down * step + (PEDAL_DELAY if any(u == down for _, u in pedal) else 0)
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
    onsets = {round(n[0], 3) for n in notes}
    grid = bar_aligned_grid(onsets, song.grid) if song.has_video else steady_grid(onsets, song.stretches)
    from .hands import sheet_step

    releases = {
        (note_pitch(r["note"]), sheet_step(song, r)): int(r["sixteenths"]) * song.grid // 16
        for r in song.config.get("corrections", {}).get("release", [])
    }
    qnotes, qpedal, grid_times, end_bar = quantize(notes, pedal, grid, song.grid, song.held_hands, releases)
    score = (song.grid, song.title, song.artist, song.config["score"]["key"], song.tempos)
    hands = [("Right Hand", "R"), ("Left Hand", "L")]
    stretches = [] if song.has_video else [s.first // song.grid for s in song.stretches]
    write(str(song.hands_mid), qnotes, qpedal, grid_times, end_bar, hands, *score, stretches)
    write(str(song.both_hands_mid), qnotes, qpedal, grid_times, end_bar, [("Both Hands", "RL")], *score, stretches)
    return len(qnotes), end_bar // song.grid, len(qpedal)
