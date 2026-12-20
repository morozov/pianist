"""A song whose recording changes tempo, written in a flat key, with sections and hand splits it names."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import mido
import numpy as np

from pianist.engrave import pitch_xml, section_layout
from pianist.hands import on_grid, split_at
from pianist.quantize import steady_grid, write
from pianist.song import Song, note_pitch

BB1, GB3, BB3, DB4 = 34, 54, 58, 61


def song(score: dict[str, Any] | None = None) -> Song:
    """A song on an eighth-note grid: 120 BPM from 1.0 s, then 150 BPM from bar 3 at 5.1 s."""
    config = {
        "recording": {
            "start": 1.0,
            "bpm": 120,
            "min_velocity": 30,
            "min_length": 0.05,
            "max_offset": 0.06,
            "change": [{"bar": 3, "start": 5.1, "bpm": 150}],
        },
        "score": {"bpm": 120, "key": "Bbm", "change": [{"bar": 3, "bpm": 150}]} | (score or {}),
    }
    return Song(Path("song"), config)


def note(start: float, pitch: int, length: float = 0.2, velocity: int = 70) -> SimpleNamespace:
    return SimpleNamespace(start=start, end=start + length, pitch=pitch, velocity=velocity)


def test_each_stretch_counts_its_steps_from_its_own_start() -> None:
    times, idx, time_of = steady_grid([1.0, 1.26, 4.75, 5.1, 5.3], song().stretches)
    assert idx.tolist() == [0, 1, 15, 16, 17]
    assert np.allclose(time_of(np.array([1, 15, 16, 17])), [1.25, 4.75, 5.1, 5.3])


def test_the_score_has_a_tempo_for_each_change() -> None:
    assert song().tempos == {0: 120, 2: 150}


def test_the_midi_changes_tempo_at_the_bar_the_score_names(tmp_path: Path) -> None:
    grid_times = steady_grid([], song().stretches)[2](np.arange(0, 33))
    notes = [(0, 1, BB3, 70, "R"), (16, 17, BB3, 70, "R")]
    path = tmp_path / "song.mid"
    write(
        str(path),
        notes,
        [],
        grid_times,
        32,
        [("Both Hands", "RL")],
        8,
        "Song",
        "Artist",
        "Bbm",
        {0: 120, 2: 150},
    )
    tempos = []
    now = 0
    for msg in mido.MidiFile(str(path)).tracks[0]:
        now += msg.time
        if msg.type == "set_tempo":
            tempos.append((now, round(mido.tempo2bpm(msg.tempo))))
    assert tempos == [(0, 120), (2 * 4 * 480, 150)]


def test_a_flat_key_spells_black_keys_as_flats() -> None:
    assert pitch_xml(BB3, flats=True) == "<pitch><step>B</step><alter>-1</alter><octave>3</octave></pitch>"
    assert pitch_xml(BB3) == "<pitch><step>A</step><alter>1</alter><octave>3</octave></pitch>"


def test_note_names_take_flats() -> None:
    assert [note_pitch(n) for n in ("Bb1", "Gb3", "Db4", "A#3")] == [BB1, GB3, DB4, BB3]


def test_named_sections_start_lines_of_four_bars() -> None:
    lines, sections = section_layout({0: "A", 6: "B"}, 12)
    assert lines == [0, 4, 6, 10]
    assert sections == {0: "A", 6: "B"}


def test_a_split_point_gives_the_right_hand_every_note_from_it_up_in_its_bars_only() -> None:
    first_bar = [note(1.0, BB1), note(1.25, GB3), note(1.5, BB3)]
    third_bar = [note(5.1, BB1), note(5.3, GB3)]
    left, right = split_at(
        song({"hands": [{"first": 1, "last": 1, "right_from": "Gb3"}]}), [*first_bar, *third_bar], []
    )
    assert [(n.start, n.pitch) for n in right] == [(1.25, GB3), (1.5, BB3)]
    assert [(n.start, n.pitch) for n in left] == [(1.0, BB1), (5.1, BB1), (5.3, GB3)]


def test_a_note_shorter_than_the_recordings_minimum_is_no_strike() -> None:
    kept = on_grid(song(), [note(1.0, BB3, length=0.01), note(1.25, DB4)])
    assert [n.pitch for n in kept] == [DB4]


def test_a_note_off_the_step_of_the_next_tempo_is_no_strike() -> None:
    # 4.96 s is near where the old tempo would put bar 3, but bar 3 starts at 5.1 s
    kept = on_grid(song(), [note(4.96, BB3), note(5.1, DB4)])
    assert [n.pitch for n in kept] == [DB4]


def test_a_note_on_the_last_step_before_a_slowdown_is_kept() -> None:
    slower = song()
    slower.config["recording"]["change"] = [{"bar": 3, "start": 5.0, "bpm": 60}]
    kept = on_grid(slower, [note(4.75, BB3), note(5.0, DB4)])
    assert [n.pitch for n in kept] == [BB3, DB4]


def test_a_change_to_a_slower_tempo_is_no_held_bar(tmp_path: Path) -> None:
    from pianist.engrave import read_midi

    slower = song()
    slower.config["recording"]["change"][0]["bpm"] = 59
    slower.config["score"]["change"][0]["bpm"] = 60
    grid_times = steady_grid([], slower.stretches)[2](np.arange(0, 33))
    notes = [(k, k + 1, BB3, 70, "R") for k in range(0, 32, 2)]
    path = tmp_path / "song.mid"
    hands = [("Right Hand", "R"), ("Left Hand", "L")]
    write(str(path), notes, [], grid_times, 32, hands, 8, "Song", "Artist", "Bbm", slower.tempos)
    tempos = [round(mido.tempo2bpm(m.tempo)) for m in mido.MidiFile(str(path)).tracks[0] if m.type == "set_tempo"]
    assert tempos == [120, 60]
    assert read_midi(str(path), 8, slower.tempos)[3] is None


def test_a_split_point_chord_too_wide_for_the_left_hand_gives_its_top_note_to_the_right() -> None:
    GB2, GB4 = 42, 66
    split = song({"hands": [{"first": 1, "last": 1, "right_from": "Eb4"}]})
    left, right = split_at(split, [note(1.0, GB2), note(1.0, GB3), note(1.0, DB4)], [note(1.0, GB4)])
    assert [n.pitch for n in left] == [GB2, GB3]
    assert [n.pitch for n in right] == [DB4, GB4]


def test_a_recording_that_slows_under_a_steady_score_tempo_holds_no_bar(tmp_path: Path) -> None:
    from pianist.engrave import read_midi

    steady = song()
    steady.config["recording"]["change"] = [{"bar": 4, "start": 7.0, "bpm": 60}]
    grid_times = steady_grid([], steady.stretches)[2](np.arange(0, 33))
    notes = [(k, k + 1, BB3, 70, "R") for k in range(0, 32, 2)]
    path = tmp_path / "song.mid"
    hands = [("Right Hand", "R"), ("Left Hand", "L")]
    write(str(path), notes, [], grid_times, 32, hands, 8, "Song", "Artist", "Bbm", {0: 120}, [0, 3])
    tempos = [round(mido.tempo2bpm(m.tempo)) for m in mido.MidiFile(str(path)).tracks[0] if m.type == "set_tempo"]
    assert tempos == [120]
    assert read_midi(str(path), 8)[3] is None


def test_the_opening_tempo_is_no_held_bar_without_a_tempo_map(tmp_path: Path) -> None:
    from pianist.engrave import read_midi

    midi = mido.MidiFile(ticks_per_beat=480)
    midi.tracks.append(mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(130))]))
    midi.tracks.append(
        mido.MidiTrack(
            [
                mido.MetaMessage("track_name", name="Right Hand"),
                mido.Message("note_on", note=BB3, velocity=70),
                mido.Message("note_off", note=BB3, time=1920),
            ]
        )
    )
    path = tmp_path / "song.mid"
    midi.save(str(path))
    assert read_midi(str(path), 8)[3] is None
