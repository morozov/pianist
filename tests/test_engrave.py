"""Engraving lengths that no single note or rest can show."""

import xml.etree.ElementTree as ET

from pianist.engrave import LEFT, held_xml, pieces


def notes_of(xml: str) -> list[ET.Element]:
    return list(ET.fromstring(f"<m>{xml}</m>"))


def test_five_and_seven_eighths_split_into_representable_lengths() -> None:
    assert pieces(5, 8) == [4, 1]
    assert pieces(7, 8) == [6, 1]
    assert pieces(8, 8) == [8]


def test_a_held_note_of_five_eighths_is_two_tied_notes_filling_the_bar() -> None:
    elements = notes_of(held_xml({0: [48], 5: [55]}, LEFT, 8))
    durations = [int(e.findtext("duration") or 0) for e in elements]
    assert durations == [4, 1, 3]
    assert [t.get("type") for t in elements[0].findall("tie") + elements[1].findall("tie")] == ["start", "stop"]


def test_a_leading_rest_of_five_eighths_is_split_and_the_bar_stays_full() -> None:
    elements = notes_of(held_xml({5: [48]}, LEFT, 8))
    assert [int(e.findtext("duration") or 0) for e in elements] == [4, 1, 3]
    assert all(e.find("rest") is not None for e in elements[:2])


def test_fingering_reads_a_tied_note_as_one_strike() -> None:
    from pianist.fingering import _score_notes

    measure = f'<measure number="1">{held_xml({0: [48], 5: [55]}, LEFT, 8)}</measure>'
    struck = [(step, pitch) for step, pitch, _, _ in _score_notes(ET.fromstring(f"<part>{measure}</part>"))]
    assert struck == [(0, 48), (5, 55)]


def test_a_held_note_with_a_stop_ends_there_and_a_rest_fills_the_bar() -> None:
    elements = notes_of(held_xml({0: [40]}, LEFT, 16, {0: 2}))
    assert [int(e.findtext("duration") or 0) for e in elements] == [2, 2, 4, 8]
    assert elements[0].find("rest") is None
    assert all(e.find("rest") is not None for e in elements[1:])


def test_a_release_ends_a_held_note_on_the_grid() -> None:
    import numpy as np

    from pianist.quantize import quantize

    grid = (np.array([0.0]), np.array([0]), lambda k: np.asarray(k, dtype=float))
    notes, _, _, _ = quantize([(0.0, 3.0, 40, 80, "L")], [], grid, 16, "L", {(40, 0): 2})
    assert notes == [(0, 2, 40, 80, "L")]
    held, _, _, _ = quantize([(0.0, 3.0, 40, 80, "L")], [], grid, 16, "L")
    assert held == [(0, 16, 40, 80, "L")]


def test_a_chord_ends_when_its_first_note_does(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import mido

    from pianist.engrave import read_midi

    mid = mido.MidiFile(ticks_per_beat=480)
    left = mido.MidiTrack([mido.MetaMessage("track_name", name="Left Hand")])
    left += [mido.Message("note_on", note=45, velocity=80), mido.Message("note_on", note=57, velocity=80)]
    left += [mido.Message("note_off", note=57, time=240), mido.Message("note_off", note=45, time=1680)]
    mid.tracks.append(left)
    mid.save(tmp_path / "hands.mid")
    _, stops, *_ = read_midi(str(tmp_path / "hands.mid"), 16)
    assert stops == {(0, "L"): 2}
