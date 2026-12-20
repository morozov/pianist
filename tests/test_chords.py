"""Chords a song lists in [score] chord as roman numerals, as the score and the player show them."""

from pathlib import Path

import pytest

from pianist.engrave import harmony_xml, key_name
from pianist.song import Chord, Song, parse_numeral


def song(chord: list[dict[str, object]], key: str = "Bbm") -> Song:
    """A song on an eighth-note grid with the given key and chord list."""
    return Song(Path("song"), {"recording": {}, "score": {"bpm": 120, "key": key, "chord": chord}})


def test_a_chord_counts_its_step_from_its_bar_and_beat() -> None:
    chords = song([{"bar": 1, "numeral": "i"}, {"bar": 2, "beat": 3, "numeral": "i/7"}]).chords
    assert chords == [Chord(0, "i", "Bb", "m", None), Chord(12, "i/7", "Bb", "m", "Ab")]


@pytest.mark.parametrize(
    ("numeral", "symbol"),
    [("i", "B♭m"), ("iv", "E♭m"), ("VI", "G♭"), ("VII", "A♭"), ("V7", "F7"), ("III", "D♭"), ("bII", "C♭")],
)
def test_a_numeral_in_a_minor_key_spells_its_degree_of_the_natural_minor(numeral: str, symbol: str) -> None:
    assert parse_numeral(numeral, "Bbm", 0).symbol == symbol


def test_a_numeral_in_a_major_key_spells_its_degree_of_the_major_scale() -> None:
    assert [parse_numeral(n, "E", 0).symbol for n in ["I", "ii", "V7", "vi/1"]] == ["E", "F♯m", "B7", "C♯m/E"]


def test_a_numeral_prints_with_flat_and_sharp_signs() -> None:
    assert parse_numeral("bVII", "Em", 0).numeral == "♭VII"


@pytest.mark.parametrize("numeral", ["viii", "Iv", "V9", "i/8", "Bbm"])
def test_an_unknown_numeral_is_an_error(numeral: str) -> None:
    with pytest.raises(ValueError, match="unknown roman numeral"):
        parse_numeral(numeral, "Bbm", 0)


@pytest.mark.parametrize("numeral", ["bVI", "i/b7"])
def test_a_numeral_that_needs_a_double_flat_is_an_error(numeral: str) -> None:
    with pytest.raises(ValueError, match="double flat or sharp"):
        parse_numeral(numeral, "Bbm", 0)


def test_chords_out_of_order_are_an_error() -> None:
    with pytest.raises(ValueError, match="not after"):
        _ = song([{"bar": 2, "numeral": "i"}, {"bar": 1, "beat": 3, "numeral": "VII"}]).chords


@pytest.mark.parametrize("beat", [5, 0, 3.5])
def test_a_beat_that_is_not_one_of_the_bars_four_is_an_error(beat: object) -> None:
    with pytest.raises(ValueError, match="from 1 to 4"):
        _ = song([{"bar": 1, "beat": beat, "numeral": "i"}]).chords


@pytest.mark.parametrize("bar", [0, 1.5])
def test_a_bar_that_is_not_a_whole_number_from_one_is_an_error(bar: object) -> None:
    with pytest.raises(ValueError, match="from 1"):
        _ = song([{"bar": bar, "numeral": "i"}]).chords


def test_a_chord_after_the_downbeat_is_offset_into_its_bar() -> None:
    xml = harmony_xml(parse_numeral("i/7", "Bbm", 12), 4)
    assert "<root-step>B</root-step><root-alter>-1</root-alter>" in xml
    assert '<kind text="m">minor</kind>' in xml
    assert "<bass><bass-step>A</bass-step><bass-alter>-1</bass-alter></bass>" in xml
    assert "<offset>4</offset>" in xml


def test_a_chord_on_the_downbeat_has_no_offset() -> None:
    assert "<offset>" not in harmony_xml(parse_numeral("V7", "Bbm", 0), 0)


def test_a_key_reads_as_its_tonic_and_mode() -> None:
    assert key_name("Bbm") == "B♭ minor"
    assert key_name("Em") == "E minor"
