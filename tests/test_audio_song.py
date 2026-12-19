"""A song taken from a recording alone: the hand split by reach and a sixteenth-note score."""

import re
from types import SimpleNamespace

from pianist.engrave import RIGHT, beam_marks, held_xml, key_xml, pieces
from pianist.hands import split_by_reach

E2, A2, E3, G3, A3, B3, C4, D4, E4 = 40, 45, 52, 55, 57, 59, 60, 62, 64
QUICK, HOLD, BAR = 0.33, 0.87, 3.5  # seconds: 1.5 sixteenths, a beat and a bar at 69 BPM


def note(start: float, pitch: int) -> SimpleNamespace:
    return SimpleNamespace(start=start, pitch=pitch)


def test_reach_split_gives_the_bass_to_the_left_hand_and_the_chord_to_the_right() -> None:
    left, right = split_by_reach([note(0.0, E4), note(0.002, A2), note(0.004, B3), note(0.004, C4)], QUICK, HOLD, BAR)
    assert [n.pitch for n in left] == [A2]
    assert [n.pitch for n in right] == [B3, C4, E4]


def test_reach_split_keeps_a_lone_note_with_the_nearer_hand() -> None:
    left, right = split_by_reach(
        [note(0.0, A2), note(0.0, B3), note(0.0, C4), note(0.0, E4), note(0.4, A3)], QUICK, HOLD, BAR
    )
    assert [n.pitch for n in right] == [B3, C4, E4, A3]


def test_reach_split_gives_a_quick_low_note_to_the_left_thumb() -> None:
    chord = [note(0.0, E2), note(0.0, G3), note(0.0, B3), note(0.0, D4)]
    left, right = split_by_reach([*chord, note(0.22, G3), note(0.44, E3)], QUICK, HOLD, BAR)
    assert [n.pitch for n in left] == [E2, E3]
    assert [n.pitch for n in right] == [G3, B3, D4, G3]


def test_reach_split_gives_a_note_out_of_the_right_hands_octave_to_the_left_thumb() -> None:
    F2, F3, A4 = 41, 53, 69
    chord = [note(0.0, F2), note(0.0, A3), note(0.0, C4), note(0.0, A4)]
    left, right = split_by_reach([*chord, note(0.43, F3)], QUICK, HOLD, BAR)
    assert [n.pitch for n in left] == [F2, F3]


def test_reach_split_gives_the_low_note_of_a_right_hand_stretch_to_the_left_thumb() -> None:
    G2, F3, A4 = 43, 53, 69
    notes = [
        note(0.0, G2),
        note(0.0, B3),
        note(0.0, E4),
        note(0.22, F3),
        note(0.44, A3),
        note(0.44, C4),
        note(0.44, A4),
    ]
    left, right = split_by_reach(notes, QUICK, HOLD, BAR)
    assert [n.pitch for n in left] == [G2, F3]
    assert [n.pitch for n in right] == [B3, E4, A3, C4, A4]


def test_sixteenth_grid_lengths_split_into_representable_pieces() -> None:
    assert pieces(5, 16) == [4, 1]
    assert pieces(7, 16) == [6, 1]
    assert pieces(16, 16) == [16]


def test_sixteenths_get_a_second_beam_and_a_lone_one_a_hook() -> None:
    assert beam_marks({0: 1, 1: 1, 2: 2}, 16) == {0: ["begin", "begin"], 1: ["continue", "end"], 2: ["end"]}
    assert beam_marks({4: 3, 7: 1}, 16) == {4: ["begin"], 7: ["end", "backward hook"]}


def test_a_held_hand_on_a_sixteenth_grid_fills_the_bar() -> None:
    xml = held_xml({0: [C4], 2: [A3], 13: [E4]}, RIGHT, 16)
    assert sum(int(d) for d in re.findall(r"<duration>(\d+)</duration>", xml)) == 16


def test_key_names_map_to_fifths() -> None:
    assert key_xml("Em") == "<key><fifths>1</fifths><mode>minor</mode></key>"
    assert key_xml("Am") == "<key><fifths>0</fifths><mode>minor</mode></key>"
    assert key_xml("F") == "<key><fifths>-1</fifths><mode>major</mode></key>"


def test_reach_split_keeps_the_left_hand_at_or_below_e4() -> None:
    F2, F3, F4, B4, C5, C6 = 41, 53, 65, 71, 72, 84
    notes = [note(0.0, F2), note(0.0, F3), note(0.43, B4), note(0.65, F4), note(0.87, C5), note(0.87, C6)]
    left, right = split_by_reach(notes, QUICK, HOLD, BAR)
    assert [n.pitch for n in left] == [F2, F3]
    assert [n.pitch for n in right] == [B4, F4, C5, C6]


def test_reach_split_keeps_an_octave_on_one_grid_step_in_one_hand() -> None:
    B4, C5, E5, B5, C6 = 71, 72, 76, 83, 84
    step = 0.2174  # a sixteenth at 69 BPM
    line = [[A2, A3, C5, C6], [B4, B5], [E4, E5], [C5, C6], [B4, B5], [E4, E5]]
    notes = [note(k * step + (0.05 if q == E4 else 0), q) for k, chord in enumerate(line) for q in chord]
    left, right = split_by_reach(notes, 1.5 * step, 4 * step, 16 * step, together=step / 2)
    assert [n.pitch for n in left] == [A2, A3]


def test_reach_split_leaves_a_right_hand_octave_whole() -> None:
    B4, C5, E5, B5, C6 = 71, 72, 76, 83, 84
    step = 0.2174  # a sixteenth at 69 BPM
    line = [[A2, A3, C5, C6], [B4, B5], [E4, E5], [C5, C6], [B4, B5], [E4, E5], [C5, C6], [B4, B5], [E4, E5]]
    notes = [note(k * step, q) for k, chord in enumerate(line) for q in chord]
    left, right = split_by_reach(notes, 1.5 * step, 4 * step, 16 * step, together=step / 2)
    assert [n.pitch for n in left] == [A2, A3]


def test_reach_split_gives_a_low_note_between_upper_octaves_to_the_left_hand() -> None:
    B4, C5, B5, C6 = 71, 72, 83, 84
    step = 0.2174  # a sixteenth at 69 BPM
    line = [[A2, A3, C5, C6], [B4, B5], [E4], [C5, C6]]
    notes = [note(k * step, q) for k, chord in enumerate(line) for q in chord]
    left, right = split_by_reach(notes, 1.5 * step, 4 * step, 16 * step, together=step / 2)
    assert [n.pitch for n in left] == [A2, A3, E4]
