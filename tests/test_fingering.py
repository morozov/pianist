from pianist.fingering import chord_fingers, repeat_fingers, unfingered_chords

A2, G2, B3, C4, E4 = 45, 43, 59, 60, 64
GRID = 16


def test_a_repeated_figure_takes_the_fingers_of_its_first_bar() -> None:
    fingers = {(0, A2, "L"): 2, (11, A2, "L"): 2, (16, G2, "L"): 3, (64, A2, "L"): 5, (67, A2, "L"): 4}
    assert repeat_fingers(fingers, set(), GRID) == {(64, A2, "L"): 2, (67, A2, "L"): 2}


def test_a_key_struck_again_keeps_its_finger() -> None:
    fingers = {(0, A2, "L"): 5, (6, A2, "L"): 5, (14, A2, "L"): 4}
    assert repeat_fingers(fingers, set(), GRID) == {(14, A2, "L"): 5}


def test_a_varied_chord_takes_the_first_bars_fingers_for_its_shared_notes() -> None:
    first = {(0, B3, "R"): 1, (0, E4, "R"): 4, (2, C4, "R"): 2}
    later = {(16, B3, "R"): 2, (16, C4, "R"): 3, (16, E4, "R"): 5, (18, C4, "R"): 3}
    assert repeat_fingers(first | later, set(), GRID) == {(16, B3, "R"): 1, (16, E4, "R"): 4, (18, C4, "R"): 2}


def test_a_varied_chord_keeps_its_own_fingers_when_copying_would_repeat_a_finger() -> None:
    first = {(0, B3, "R"): 1, (0, E4, "R"): 4}
    later = {(16, B3, "R"): 2, (16, C4, "R"): 4, (16, E4, "R"): 5}
    assert repeat_fingers(first | later, set(), GRID) == {}


def test_a_fixed_finger_stays() -> None:
    fingers = {(0, A2, "L"): 2, (16, A2, "L"): 5}
    assert repeat_fingers(fingers, {(16, A2, "L")}, GRID) == {}


def test_a_chord_with_an_unfingered_note_is_fingered_whole() -> None:
    fingers = {(0, B3, "R"): 0, (0, C4, "R"): 1, (0, E4, "R"): 5, (2, C4, "R"): 2}
    assert unfingered_chords(fingers, {(0, E4, "R")}) == {(0, B3, "R"), (0, C4, "R")}


def test_a_chord_by_the_chord_rule_gives_each_key_its_own_finger() -> None:
    A3, A4, C5, C6 = 57, 69, 72, 84
    notes = {(0, A3, "R"), (0, E4, "R"), (0, A4, "R"), (0, C5, "R"), (0, C6, "R")}
    fingers = chord_fingers(notes, {})
    assert sorted(fingers.values()) == [1, 2, 3, 4, 5]
