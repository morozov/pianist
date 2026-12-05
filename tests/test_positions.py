"""Hand positions: which keys a hand may hold at once, and where one position ends."""

from pianist.player_data import NoteRow, hand_positions, playable

C3, E3, G3, C4, E4, G4, A4 = 48, 52, 55, 60, 64, 67, 69
BAR = 2.0  # seconds


def note(start: float, pitch: int, hand: str, finger: int) -> NoteRow:
    """A song.json note row: start, end, pitch, velocity, hand, finger."""
    return (start, start + 0.25, pitch, 80, hand, finger)


def test_right_hand_fingers_rise_with_pitch() -> None:
    assert playable({C4: 1, E4: 3, G4: 5}, "R")
    assert not playable({C4: 5, E4: 3, G4: 1}, "R")


def test_left_hand_fingers_fall_with_pitch() -> None:
    assert playable({C3: 5, E3: 3, G3: 1}, "L")
    assert not playable({C3: 1, E3: 3, G3: 5}, "L")


def test_one_key_per_finger() -> None:
    assert not playable({C4: 1, E4: 1}, "R")


def test_span_beyond_an_octave_is_unplayable() -> None:
    assert playable({C4: 1, C4 + 12: 5}, "R")
    assert not playable({C4: 1, C4 + 13: 5}, "R")


def test_finger_moving_to_another_key_starts_a_new_position() -> None:
    notes = [note(0.0, C4, "R", 1), note(0.5, E4, "R", 3), note(1.0, G4, "R", 1)]
    positions = hand_positions(notes, BAR, end=2.0)
    assert [p["keys"] for p in positions] == [{str(C4): 1, str(E4): 3}, {str(G4): 1}]


def test_switch_lands_between_the_last_old_note_and_the_first_new_one() -> None:
    notes = [note(0.0, C4, "R", 1), note(1.0, G4, "R", 1)]
    first, second = hand_positions(notes, BAR, end=2.0)
    assert first["t1"] == second["t0"] == 0.5


def test_key_first_played_after_the_first_bar_starts_a_new_position() -> None:
    late = BAR + 0.5
    notes = [note(0.0, C4, "R", 1), note(0.5, E4, "R", 3), note(late, A4, "R", 5)]
    positions = hand_positions(notes, BAR, end=late + 1)
    assert [sorted(p["keys"]) for p in positions] == [sorted([str(C4), str(E4)]), [str(A4)]]


def test_hands_are_grouped_separately() -> None:
    notes = [note(0.0, C3, "L", 5), note(0.0, C4, "R", 1)]
    positions = hand_positions(notes, BAR, end=1.0)
    assert sorted(p["h"] for p in positions) == ["L", "R"]
