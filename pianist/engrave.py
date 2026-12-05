"""Engrave the two-hand MIDI as a piano grand staff that shows each hand's patterns.

The right hand is on the upper staff, written as struck: eighth notes and rests.
The left hand is on the lower staff, written as held: each bass note lasts until
the hand plays again. Each hand's notes are beamed by its own figure within the
half bar. Section letters, one four-bar phrase per line and sustain
pedal marks frame the patterns. The lower staff uses treble clef in bars where
the left hand stays at A3 or above, bass clef elsewhere. Tempo and pedal carry
playback instructions as well as printed marks.
"""

from xml.sax.saxutils import escape

import mido

from .song import Song

EIGHTH = 240
BAR = 8
HALF = 4
SLOW_BPM = 110
TREBLE_FLOOR = 57  # A3
STEPS = ["C", "C", "D", "D", "E", "F", "F", "G", "G", "A", "A", "B"]
ALTER = [0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0]
HELD: dict[int, tuple[str, bool]] = {
    1: ("eighth", False),
    2: ("quarter", False),
    3: ("quarter", True),
    4: ("half", False),
    6: ("half", True),
    8: ("whole", False),
}
StaffVoice = tuple[int, int]
RIGHT: StaffVoice = (1, 1)
LEFT: StaffVoice = (2, 5)
# Pitches struck at each eighth, by hand: {eighth: {"R": [pitches], "L": [pitches]}}.
Grid = dict[int, dict[str, list[int]]]
PedalEvent = tuple[int, bool]  # eighth, pedal down


def read_midi(path: str) -> tuple[Grid, list[PedalEvent], int | None, int | None, int]:
    """Return the note grid, pedal events, the held bar, its tempo and the bar count.

    The grid maps each eighth to {"R": [pitches], "L": [pitches]}.
    """
    mid = mido.MidiFile(path)
    grid: Grid = {}
    pedal: list[PedalEvent] = []
    held_bar: int | None = None
    held_bpm: int | None = None
    for tr in mid.tracks:
        now = 0
        for msg in tr:
            now += msg.time
            if msg.type == "set_tempo" and mido.tempo2bpm(msg.tempo) < SLOW_BPM and held_bar is None:
                held_bar, held_bpm = now // (EIGHTH * BAR), round(mido.tempo2bpm(msg.tempo))
            if tr.name not in ("Right Hand", "Left Hand"):
                continue
            hand = tr.name[0]
            if msg.type == "note_on" and msg.velocity:
                grid.setdefault(now // EIGHTH, {"R": [], "L": []})[hand].append(msg.note)
            elif msg.type == "control_change" and msg.control == 64 and hand == "R":
                pedal.append((round(now / EIGHTH), msg.value >= 64))
    return grid, pedal, held_bar, held_bpm, max(grid) // BAR + 1


def hand_in_bar(grid: Grid, b: int, hand: str) -> dict[int, list[int]]:
    return {i: grid[b * BAR + i][hand] for i in range(BAR) if grid.get(b * BAR + i, {}).get(hand)}


def pedal_marks(events: list[PedalEvent]) -> dict[int, list[str]]:
    """Turn pedal up/down events into stop and start marks at eighth positions.

    A quick release and press is written as a stop followed by a start at the
    same eighth, not as a "change" mark, so every pedal span opens with its own
    press. A player that loses the pedal across a rest picks it up again.
    """
    marks: dict[int, list[str]] = {}
    pending_up: int | None = None
    for pos, down in sorted(events):
        if down:
            if pending_up is not None and pos - pending_up <= 1:
                marks[pending_up] = ["stop", "start"]
            else:
                if pending_up is not None:
                    marks[pending_up] = ["stop"]
                marks[pos] = ["start"]
            pending_up = None
        else:
            pending_up = pos
    if pending_up is not None:
        marks[pending_up] = ["stop"]
    return marks


def chord_of_bar(grid: Grid, b: int) -> tuple[int, bool] | None:
    """Name the bar's chord from the left hand's lowest note and the third above it."""
    left = [p for ps in hand_in_bar(grid, b, "L").values() for p in ps]
    if not left:
        return None
    root = min(left) % 12
    classes = {p % 12 for k in range(b * BAR, b * BAR + BAR) for c in grid.get(k, {}).values() for p in c}
    return root, (root + 3) % 12 in classes and (root + 4) % 12 not in classes


def phrase_layout(grid: Grid, held_bar: int | None, n_bars: int) -> tuple[list[int], dict[int, str]]:
    """Return line starts (0-based bars) and section letters.

    A section starts after the held bar and where a repeated chord gives way to a
    cycling progression. Lines hold four bars; the held bar ends the line before it.
    """
    chords = [chord_of_bar(grid, b) for b in range(n_bars)]
    starts = [0]
    if held_bar is not None and held_bar + 1 < n_bars:
        starts.append(held_bar + 1)
    for b in range(1, n_bars - 1):
        if b > starts[-1] and chords[b] == chords[b - 1] and chords[b + 1] != chords[b]:
            starts.append(b)
    starts = sorted(set(starts))
    lines: list[int] = []
    for i, s in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else n_bars
        lines += list(range(s, end - (1 if held_bar is not None and end == held_bar + 1 else 0), 4))
    return sorted(set(lines)), {s: chr(ord("A") + i) for i, s in enumerate(starts)}


def left_clef(grid: Grid, b: int) -> str:
    pitches = [p for ps in hand_in_bar(grid, b, "L").values() for p in ps]
    return "G" if pitches and min(pitches) >= TREBLE_FLOOR else "F"


def pitch_xml(midi: int) -> str:
    alter = f"<alter>{ALTER[midi % 12]}</alter>" if ALTER[midi % 12] else ""
    return f"<pitch><step>{STEPS[midi % 12]}</step>{alter}<octave>{midi // 12 - 1}</octave></pitch>"


def note_xml(
    pitches: list[int],
    hand: StaffVoice,
    duration: int,
    kind: str,
    dotted: bool = False,
    beam: str | None = None,
    notations: str = "",
    tie: str | None = None,
) -> str:
    """One <note> per pitch, stacked as a chord. `tie` is "start" or "stop" for a note tied across pieces."""
    staff, voice = hand
    tied = f'<tie type="{tie}"/>' if tie else ""
    if tie:
        notations = f'<notations><tied type="{tie}"/></notations>' + notations
    out = []
    for i, p in enumerate(sorted(pitches)):
        out.append(
            "<note>"
            + ("<chord/>" if i else "")
            + pitch_xml(p)
            + f"<duration>{duration}</duration>{tied}<voice>{voice}</voice><type>{kind}</type>"
            + ("<dot/>" if dotted else "")
            + f"<staff>{staff}</staff>"
            + (f'<beam number="1">{beam}</beam>' if beam and i == 0 else "")
            + (notations if i == 0 or tie else "")
            + "</note>"
        )
    return "".join(out)


def rest_xml(hand: StaffVoice, duration: int, kind: str | None = None, dotted: bool = False) -> str:
    staff, voice = hand
    if kind is None:
        return (
            f'<note><rest measure="yes"/><duration>{duration}</duration>'
            f"<voice>{voice}</voice><staff>{staff}</staff></note>"
        )
    return (
        f"<note><rest/><duration>{duration}</duration><voice>{voice}</voice>"
        f"<type>{kind}</type>{'<dot/>' if dotted else ''}<staff>{staff}</staff></note>"
    )


def beam_marks(positions: list[int]) -> dict[int, str]:
    """Beam a hand's notes within each half bar when there are at least two."""
    marks: dict[int, str] = {}
    for half in (range(0, HALF), range(HALF, BAR)):
        inside = [p for p in positions if p in half]
        if len(inside) > 1:
            for p in inside:
                marks[p] = "begin" if p == inside[0] else "end" if p == inside[-1] else "continue"
    return marks


def right_hand_xml(notes: dict[int, list[int]]) -> str:
    """Upper staff: eighth notes as struck, with rests filling each beat."""
    if not notes:
        return rest_xml(RIGHT, BAR)
    beams = beam_marks(sorted(notes))
    out = []
    for beat in range(0, BAR, 2):
        if beat not in notes and beat + 1 not in notes:
            out.append(rest_xml(RIGHT, 2, "quarter"))
            continue
        for i in (beat, beat + 1):
            out.append(
                note_xml(notes[i], RIGHT, 1, "eighth", beam=beams.get(i))
                if i in notes
                else rest_xml(RIGHT, 1, "eighth")
            )
    return "".join(out)


def left_hand_xml(notes: dict[int, list[int]]) -> str:
    """Lower staff: each bass note held until the hand plays again."""
    if not notes:
        return rest_xml(LEFT, BAR)
    starts = sorted(notes)
    ends = starts[1:] + [BAR]
    out = []
    for length in pieces(starts[0]):
        out.append(rest_xml(LEFT, length, *HELD[length]))
    beams = beam_marks([s for s, e in zip(starts, ends) if e - s == 1])
    for s, e in zip(starts, ends):
        parts = pieces(e - s)
        for i, length in enumerate(parts):
            kind, dotted = HELD[length]
            tie = None if len(parts) == 1 else "start" if i == 0 else "stop"
            out.append(note_xml(notes[s], LEFT, length, kind, dotted, beam=beams.get(s) if i == 0 else None, tie=tie))
    return "".join(out)


def pieces(length: int) -> list[int]:
    """Split a length in eighths into lengths a single note or rest can show, longest first: 5 is 4 + 1."""
    out = []
    while length:
        piece = max(n for n in HELD if n <= length)
        out.append(piece)
        length -= piece
    return out


def direction_xml(body: str, placement: str, staff: int, sound: str = "") -> str:
    return (
        f'<direction placement="{placement}"><direction-type>{body}</direction-type>'
        f"<staff>{staff}</staff>{sound}</direction>"
    )


def clef_xml(number: int, sign: str) -> str:
    return f'<clef number="{number}"><sign>{sign}</sign><line>{2 if sign == "G" else 4}</line></clef>'


def pedal_xml(kind: str, offset: int) -> str:
    """A printed pedal mark plus the <sound> that makes a player hold the sound.

    It is written at the start of the bar and moved to its eighth with <offset>,
    so it needs no voice of its own.
    """
    sign = "yes" if kind == "start" else "no"
    at = f"<offset>{offset}</offset>" if offset else ""
    sound = f'<sound damper-pedal="{"yes" if kind == "start" else "no"}">{at}</sound>'
    return (
        f'<direction placement="below"><direction-type><pedal type="{kind}" line="yes" sign="{sign}"/>'
        f"</direction-type>{at}<staff>2</staff>{sound}</direction>"
    )


def measure_xml(
    b: int,
    grid: Grid,
    marks: dict[int, list[str]],
    held_bar: int | None,
    held_bpm: int | None,
    clefs: list[str],
    lines: list[int],
    sections: dict[int, str],
    bpm: float,
) -> str:
    parts = [f'<measure number="{b + 1}">']
    if b in lines and b:
        parts.append('<print new-system="yes"/>')
    if b == 0:
        parts.append(
            "<attributes><divisions>2</divisions><key><fifths>1</fifths><mode>minor</mode></key>"
            "<time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves>"
            f"{clef_xml(1, 'G')}{clef_xml(2, clefs[0])}</attributes>"
        )
        parts.append(
            direction_xml(
                f"<metronome><beat-unit>quarter</beat-unit><per-minute>{bpm}</per-minute></metronome>",
                "above",
                1,
                f'<sound tempo="{bpm}"/>',
            )
        )
    elif clefs[b] != clefs[b - 1]:
        parts.append(f"<attributes>{clef_xml(2, clefs[b])}</attributes>")
    if b == held_bar:
        parts.append(f'<sound tempo="{held_bpm}"/>')
    elif held_bar is not None and b == held_bar + 1:
        parts.append(f'<sound tempo="{bpm}"/>')
    if b in sections:
        parts.append(direction_xml(f"<rehearsal>{sections[b]}</rehearsal>", "above", 1))

    if b == held_bar:
        parts.append(
            note_xml(
                grid[b * BAR]["R"], RIGHT, BAR, "whole", notations='<notations><fermata type="upright"/></notations>'
            )
        )
    else:
        parts.append(right_hand_xml(hand_in_bar(grid, b, "R")))
    parts.append(f"<backup><duration>{BAR}</duration></backup>")
    for i in range(BAR):
        if b * BAR + i in marks:
            for kind in marks[b * BAR + i]:
                parts.append(pedal_xml(kind, i))
    parts.append(left_hand_xml(hand_in_bar(grid, b, "L")))
    parts.append("</measure>")
    return "".join(parts)


def engrave(song: Song) -> int:
    """Write <id>.musicxml from <id>.mid."""
    grid, pedal, held_bar, held_bpm, n_bars = read_midi(str(song.hands_mid))
    bpm = song.config["score"]["bpm"]
    marks = pedal_marks(pedal)
    lines, sections = phrase_layout(grid, held_bar, n_bars)
    clefs = [left_clef(grid, b) for b in range(n_bars)]
    measures = [measure_xml(b, grid, marks, held_bar, held_bpm, clefs, lines, sections, bpm) for b in range(n_bars)]
    measures[-1] = measures[-1].replace(
        "</measure>", '<barline location="right"><bar-style>light-heavy</bar-style></barline></measure>'
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" '
        '"http://www.musicxml.org/dtds/partwise.dtd">\n'
        '<score-partwise version="4.0">'
        f"<work><work-title>{escape(song.title)}</work-title></work>"
        f"<movement-title>{escape(song.title)}</movement-title>"
        f'<identification><creator type="composer">{escape(song.artist)}</creator></identification>'
        '<part-list><score-part id="P1"><part-name print-object="no">Piano</part-name>'
        '<part-abbreviation print-object="no">Pno.</part-abbreviation>'
        '<score-instrument id="P1-I1"><instrument-name>Acoustic Grand Piano</instrument-name>'
        "<instrument-sound>keyboard.piano.grand</instrument-sound></score-instrument>"
        '<midi-instrument id="P1-I1"><midi-channel>1</midi-channel><midi-program>1</midi-program>'
        "</midi-instrument></score-part></part-list>"
        '<part id="P1">' + "".join(measures) + "</part></score-partwise>\n"
    )
    song.musicxml.write_text(xml)
    return n_bars


def label_pdf(song: Song) -> None:
    """Set <id>.pdf's document title and author to the song's title and composer."""
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(song.pdf))
    writer.add_metadata({"/Title": song.title, "/Author": song.artist})
    writer.write(song.pdf)
