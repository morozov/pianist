"""Engraving lengths that no single note or rest can show."""

import xml.etree.ElementTree as ET

from pianist.engrave import left_hand_xml, pieces


def notes_of(xml: str) -> list[ET.Element]:
    return list(ET.fromstring(f"<m>{xml}</m>"))


def test_five_and_seven_eighths_split_into_representable_lengths() -> None:
    assert pieces(5) == [4, 1]
    assert pieces(7) == [6, 1]
    assert pieces(8) == [8]


def test_a_held_note_of_five_eighths_is_two_tied_notes_filling_the_bar() -> None:
    elements = notes_of(left_hand_xml({0: [48], 5: [55]}))
    durations = [int(e.findtext("duration") or 0) for e in elements]
    assert durations == [4, 1, 3]
    assert [t.get("type") for t in elements[0].findall("tie") + elements[1].findall("tie")] == ["start", "stop"]


def test_a_leading_rest_of_five_eighths_is_split_and_the_bar_stays_full() -> None:
    elements = notes_of(left_hand_xml({5: [48]}))
    assert [int(e.findtext("duration") or 0) for e in elements] == [4, 1, 3]
    assert all(e.find("rest") is not None for e in elements[:2])


def test_fingering_reads_a_tied_note_as_one_strike() -> None:
    from pianist.fingering import _score_notes

    measure = f'<measure number="1">{left_hand_xml({0: [48], 5: [55]})}</measure>'
    struck = [(eighth, pitch) for eighth, pitch, _, _ in _score_notes(ET.fromstring(f"<part>{measure}</part>"))]
    assert struck == [(0, 48), (5, 55)]
