"""Engrave the two-hand MIDI as a piano grand staff that shows each hand's patterns.

The right hand is on the upper staff, the left hand on the lower staff. A hand
the song writes as struck gets one-step notes and rests; a hand it writes as
held gets notes that last until the hand plays again. Each hand's notes are
beamed by its own figure within the half bar. Section letters, one four-bar phrase per line and sustain
pedal marks frame the patterns. The lower staff uses treble clef in bars where
the left hand stays at A3 or above, bass clef elsewhere. Tempo and pedal carry
playback instructions as well as printed marks.
"""

from xml.sax.saxutils import escape

import mido

from .song import QUALITIES, Chord, Song

TREBLE_FLOOR = 57  # A3
STEPS = ["C", "C", "D", "D", "E", "F", "F", "G", "G", "A", "A", "B"]
ALTER = [0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0]
FLAT_STEPS = ["C", "D", "D", "E", "E", "F", "G", "G", "A", "A", "B", "B"]
# The note or rest that shows a length, by length in sixteenths: (type, dotted).
SHAPES: dict[int, tuple[str, bool]] = {
    1: ("16th", False),
    2: ("eighth", False),
    3: ("eighth", True),
    4: ("quarter", False),
    6: ("quarter", True),
    8: ("half", False),
    12: ("half", True),
    16: ("whole", False),
}
FLAGGED = 3  # sixteenths: a note this short or shorter has a flag, so it is beamed
StaffVoice = tuple[int, int]
RIGHT: StaffVoice = (1, 1)
LEFT: StaffVoice = (2, 5)
# Pitches struck at each grid step, by hand: {step: {"R": [pitches], "L": [pitches]}}.
Grid = dict[int, dict[str, list[int]]]
# The step at which the first of the notes a hand strikes on a step ends, by that step and the hand.
Stops = dict[tuple[int, str], int]
PedalEvent = tuple[int, bool]  # grid step, pedal down
MAJOR = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]


def fifths(key: str) -> int:
    """The sharps (above 0) or flats (below 0) in the signature of a key name such as "Em", "Bbm" or "F#"."""
    minor = key.endswith("m")
    tonic = key[:-1] if minor else key
    names = {n: i for i, n in enumerate(MAJOR)} | {"C#": 1, "D#": 3, "F#": 6, "G#": 8, "A#": 10}
    major = (names[tonic] + (3 if minor else 0)) % 12
    count = major * 7 % 12
    return count - 12 if count > 6 else count


def key_name(key: str) -> str:
    """A key as a reader names it: "Bbm" is "B♭ minor", "F#" is "F♯ major"."""
    minor = key.endswith("m")
    tonic = (key[:-1] if minor else key).replace("b", "♭").replace("#", "♯")
    return f"{tonic} {'minor' if minor else 'major'}"


def key_xml(key: str) -> str:
    """The <key> element for a key name such as "Em", "Am" or "F#"."""
    return f"<key><fifths>{fifths(key)}</fifths><mode>{'minor' if key.endswith('m') else 'major'}</mode></key>"


def read_midi(
    path: str, bar: int, tempos: dict[int, int] | None = None
) -> tuple[Grid, Stops, list[PedalEvent], int | None, int | None, int]:
    """Return the note grid, its stops, the pedal events, the held bar, its tempo and the bar count.

    `bar` is the number of grid steps per bar. `tempos` gives the score's tempo by the
    bar it starts on, from 0; without it, the opening tempo holds for the whole score.

    The held bar is the first bar that a tempo slower than the score's tempo there starts.
    """
    mid = mido.MidiFile(path)
    step = mid.ticks_per_beat * 4 // bar
    grid: Grid = {}
    stops: Stops = {}
    pedal: list[PedalEvent] = []
    opening: float | None = None
    held_bar: int | None = None
    held_bpm: int | None = None
    for tr in mid.tracks:
        now = 0
        struck: dict[int, int] = {}
        for msg in tr:
            now += msg.time
            if msg.type == "set_tempo":
                bpm, at = mido.tempo2bpm(msg.tempo), now // (step * bar)
                if opening is None:
                    opening = bpm
                written = tempos[max(b for b in tempos if b <= at)] if tempos else round(opening)
                if round(bpm) < written and held_bar is None:
                    held_bar, held_bpm = at, round(bpm)
            if tr.name not in ("Right Hand", "Left Hand"):
                continue
            hand = tr.name[0]
            if msg.type == "note_on" and msg.velocity:
                grid.setdefault(now // step, {"R": [], "L": []})[hand].append(msg.note)
                struck[msg.note] = now // step
            elif msg.type in ("note_off", "note_on") and msg.note in struck:
                k = struck.pop(msg.note)
                stops[k, hand] = min(stops.get((k, hand), now // step), now // step)
            elif msg.type == "control_change" and msg.control == 64 and hand == "R":
                pedal.append((round(now / step), msg.value >= 64))
    return grid, stops, pedal, held_bar, held_bpm, max(grid) // bar + 1


def hand_in_bar(grid: Grid, b: int, hand: str, bar: int) -> dict[int, list[int]]:
    return {i: grid[b * bar + i][hand] for i in range(bar) if grid.get(b * bar + i, {}).get(hand)}


def pedal_marks(events: list[PedalEvent]) -> dict[int, list[str]]:
    """Turn pedal up/down events into start, change and stop marks at eighth positions.

    A quick release and press is a "change" mark: a notch in one continuous
    pedal line, so "Ped." is printed only where the pedal goes down after
    being up.
    """
    marks: dict[int, list[str]] = {}
    pending_up: int | None = None
    for pos, down in sorted(events):
        if down:
            if pending_up is not None and pos - pending_up <= 1:
                marks[pending_up] = ["change"]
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


def chord_of_bar(grid: Grid, b: int, bar: int) -> tuple[int, bool] | None:
    """Name the bar's chord from the left hand's lowest note and the third above it."""
    left = [p for ps in hand_in_bar(grid, b, "L", bar).values() for p in ps]
    if not left:
        return None
    root = min(left) % 12
    classes = {p % 12 for k in range(b * bar, b * bar + bar) for c in grid.get(k, {}).values() for p in c}
    return root, (root + 3) % 12 in classes and (root + 4) % 12 not in classes


def phrase_layout(grid: Grid, held_bar: int | None, n_bars: int, bar: int) -> tuple[list[int], dict[int, str]]:
    """Return line starts (0-based bars) and section letters.

    A section starts after the held bar and where a repeated chord gives way to a
    cycling progression. Lines hold four bars; the held bar ends the line before it.
    """
    chords = [chord_of_bar(grid, b, bar) for b in range(n_bars)]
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


def section_layout(sections: dict[int, str], n_bars: int) -> tuple[list[int], dict[int, str]]:
    """Return line starts (0-based bars) for sections the song names: four bars a line from each section's start."""
    starts = sorted(sections)
    lines: list[int] = []
    for i, s in enumerate(starts):
        lines += list(range(s, starts[i + 1] if i + 1 < len(starts) else n_bars, 4))
    return lines, sections


def left_clef(grid: Grid, b: int, bar: int) -> str:
    pitches = [p for ps in hand_in_bar(grid, b, "L", bar).values() for p in ps]
    return "G" if pitches and min(pitches) >= TREBLE_FLOOR else "F"


def pitch_xml(midi: int, flats: bool = False) -> str:
    """A <pitch>, with a black key spelled as a flat when `flats` is set and as a sharp otherwise."""
    alter = (-1 if flats else 1) * ALTER[midi % 12]
    shown = f"<alter>{alter}</alter>" if alter else ""
    step = (FLAT_STEPS if flats else STEPS)[midi % 12]
    return f"<pitch><step>{step}</step>{shown}<octave>{midi // 12 - 1}</octave></pitch>"


def note_xml(
    pitches: list[int],
    hand: StaffVoice,
    duration: int,
    kind: str,
    dotted: bool = False,
    beam: list[str] | None = None,
    notations: str = "",
    tie: str | None = None,
    flats: bool = False,
) -> str:
    """One <note> per pitch, stacked as a chord, black keys spelled as flats when `flats` is set.

    `beam` holds the beam value at each level from the first, such as ["begin"]
    or ["continue", "forward hook"]. `tie` is "start" or "stop" for a note tied
    across pieces.
    """
    staff, voice = hand
    tied = f'<tie type="{tie}"/>' if tie else ""
    if tie:
        notations = f'<notations><tied type="{tie}"/></notations>' + notations
    out = []
    for i, p in enumerate(sorted(pitches)):
        out.append(
            "<note>"
            + ("<chord/>" if i else "")
            + pitch_xml(p, flats)
            + f"<duration>{duration}</duration>{tied}<voice>{voice}</voice><type>{kind}</type>"
            + ("<dot/>" if dotted else "")
            + f"<staff>{staff}</staff>"
            + ("".join(f'<beam number="{n}">{v}</beam>' for n, v in enumerate(beam or [], 1)) if i == 0 else "")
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


def shape(length: int, bar: int) -> tuple[str, bool]:
    """The note type and dot that show `length` grid steps."""
    return SHAPES[length * 16 // bar]


def beam_marks(notes: dict[int, int], bar: int) -> dict[int, list[str]]:
    """Beam a hand's flagged notes within each half bar when there are at least two.

    `notes` maps each flagged note's step to its length in steps. The first beam
    joins the whole group. Sixteenths in a row share a second beam; a lone
    sixteenth gets a hook toward its neighbor in the group.
    """
    marks: dict[int, list[str]] = {}
    for half in (range(0, bar // 2), range(bar // 2, bar)):
        inside = [p for p in sorted(notes) if p in half]
        if len(inside) < 2:
            continue
        for i, p in enumerate(inside):
            marks[p] = ["begin" if i == 0 else "end" if i == len(inside) - 1 else "continue"]
            if notes[p] * 16 // bar != 1:
                continue
            before = i > 0 and notes[inside[i - 1]] * 16 // bar == 1
            after = i < len(inside) - 1 and notes[inside[i + 1]] * 16 // bar == 1
            if before and after:
                marks[p].append("continue")
            elif after:
                marks[p].append("begin")
            elif before:
                marks[p].append("end")
            else:
                marks[p].append("forward hook" if i < len(inside) - 1 else "backward hook")
    return marks


def hands_line(grid: Grid, b: int, bar: int) -> dict[int, tuple[int, str]]:
    """The bar's notes as one line passed between the hands, as {step: (pitch, hand)}, or {} if they are not one.

    The notes are one line when every step of the bar strikes exactly one key
    and both hands strike some of them.
    """
    line: dict[int, tuple[int, str]] = {}
    for i in range(bar):
        struck = [(p, h) for h, ps in grid.get(b * bar + i, {}).items() for p in ps]
        if len(struck) != 1:
            return {}
        line[i] = struck[0]
    return line if {h for _, h in line.values()} == {"R", "L"} else {}


def line_xml(line: dict[int, tuple[int, str]], bar: int, flats: bool = False) -> str:
    """A line passed between the hands as one beamed voice of one-step notes, each on its own hand's staff."""
    beams = beam_marks(dict.fromkeys(line, 1), bar)
    kind = shape(1, bar)[0]
    out = []
    for i, (pitch, hand) in sorted(line.items()):
        staff = RIGHT[0] if hand == "R" else LEFT[0]
        out.append(note_xml([pitch], (staff, RIGHT[1]), 1, kind, beam=beams.get(i), flats=flats))
    return "".join(out)


def struck_xml(notes: dict[int, list[int]], hand: StaffVoice, bar: int, flats: bool = False) -> str:
    """A hand written as struck: one-step notes, with rests filling each beat."""
    if not notes:
        return rest_xml(hand, bar)
    beams = beam_marks({p: 1 for p in notes}, bar)
    beat = bar // 4
    out = []
    for first in range(0, bar, beat):
        steps = range(first, first + beat)
        if not any(i in notes for i in steps):
            out.append(rest_xml(hand, beat, "quarter"))
            continue
        for i in steps:
            kind = shape(1, bar)[0]
            if i in notes:
                out.append(note_xml(notes[i], hand, 1, kind, beam=beams.get(i), flats=flats))
            else:
                out.append(rest_xml(hand, 1, kind))
    return "".join(out)


def held_xml(
    notes: dict[int, list[int]], hand: StaffVoice, bar: int, stops: dict[int, int] | None = None, flats: bool = False
) -> str:
    """A hand written as held: each note lasts until the hand plays again, never past the barline.

    `stops` ends the notes struck on a step earlier, at the step it gives; a rest fills the time after them.
    """
    if not notes:
        return rest_xml(hand, bar)
    starts = sorted(notes)
    nexts = starts[1:] + [bar]
    ends = [min(n, (stops or {}).get(s, n)) for s, n in zip(starts, nexts)]
    out = []
    for length in pieces(starts[0], bar):
        out.append(rest_xml(hand, length, *shape(length, bar)))
    beams = beam_marks(
        {s: e - s for s, e in zip(starts, ends) if len(pieces(e - s, bar)) == 1 and (e - s) * 16 // bar <= FLAGGED},
        bar,
    )
    for s, e, n in zip(starts, ends, nexts):
        parts = pieces(e - s, bar)
        for i, length in enumerate(parts):
            kind, dotted = shape(length, bar)
            tie = None if len(parts) == 1 else "start" if i == 0 else "stop"
            beam = beams.get(s) if i == 0 else None
            out.append(note_xml(notes[s], hand, length, kind, dotted, beam=beam, tie=tie, flats=flats))
        for length in rests(e, n):
            out.append(rest_xml(hand, length, *shape(length, bar)))
    return "".join(out)


def rests(start: int, end: int) -> list[int]:
    """Split the steps from `start` to `end` into rests that each start on a multiple of their own length."""
    out = []
    while start < end:
        length = 1
        while start % (2 * length) == 0 and start + 2 * length <= end:
            length *= 2
        out.append(length)
        start += length
    return out


def pieces(length: int, bar: int) -> list[int]:
    """Split a length in grid steps into lengths one note or rest can show, longest first: 5 eighths is 4 + 1."""
    out = []
    while length:
        piece = max(n * bar // 16 for n in SHAPES if n * bar % 16 == 0 and n * bar // 16 <= length)
        out.append(piece)
        length -= piece
    return out


def name_xml(name: str, tag: str) -> str:
    """The step and alter of a note name such as "Bb", as <root> or <bass> content: `tag` is "root" or "bass"."""
    alter = {"b": -1, "#": 1}.get(name[1:], 0)
    shown = f"<{tag}-alter>{alter}</{tag}-alter>" if alter else ""
    return f"<{tag}-step>{name[0]}</{tag}-step>{shown}"


def harmony_xml(chord: Chord, offset: int) -> str:
    """A chord symbol above the right hand's staff, `offset` divisions after the cursor."""
    bass = f"<bass>{name_xml(chord.bass, 'bass')}</bass>" if chord.bass else ""
    shift = f"<offset>{offset}</offset>" if offset else ""
    return (
        f'<harmony placement="above"><root>{name_xml(chord.root, "root")}</root>'
        f'<kind text="{chord.quality}">{QUALITIES[chord.quality]}</kind>{bass}{shift}<staff>1</staff></harmony>'
    )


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
    sound = f'<sound damper-pedal="{"no" if kind == "stop" else "yes"}">{at}</sound>'
    return (
        f'<direction placement="below"><direction-type><pedal type="{kind}" line="yes" sign="{sign}"/>'
        f"</direction-type>{at}<staff>2</staff>{sound}</direction>"
    )


def hand_xml(grid: Grid, stops: Stops, b: int, hand: str, song: Song) -> str:
    bar, staff = song.grid, RIGHT if hand == "R" else LEFT
    notes = hand_in_bar(grid, b, hand, bar)
    flats = fifths(song.config["score"]["key"]) < 0
    if hand not in song.held_hands:
        return struck_xml(notes, staff, bar, flats)
    own_stops = {i: stops[b * bar + i, hand] - b * bar for i in notes if (b * bar + i, hand) in stops}
    return held_xml(notes, staff, bar, own_stops, flats)


def measure_xml(
    b: int,
    grid: Grid,
    stops: Stops,
    marks: dict[int, list[str]],
    held_bar: int | None,
    held_bpm: int | None,
    clefs: list[str],
    lines: list[int],
    sections: dict[int, str],
    song: Song,
) -> str:
    bar, tempos = song.grid, song.tempos
    bpm = tempos[max(t for t in tempos if t <= b)]
    parts = [f'<measure number="{b + 1}">']
    if b in lines and b:
        parts.append('<print new-system="yes"/>')
    if b == 0:
        parts.append(
            f"<attributes><divisions>{bar // 4}</divisions>{key_xml(song.config['score']['key'])}"
            "<time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves>"
            f"{clef_xml(1, 'G')}{clef_xml(2, clefs[0])}</attributes>"
        )
    elif clefs[b] != clefs[b - 1]:
        parts.append(f"<attributes>{clef_xml(2, clefs[b])}</attributes>")
    if b in tempos:
        parts.append(
            direction_xml(
                f"<metronome><beat-unit>quarter</beat-unit><per-minute>{bpm}</per-minute></metronome>",
                "above",
                1,
                f'<sound tempo="{bpm}"/>',
            )
        )
    if b == held_bar:
        parts.append(f'<sound tempo="{held_bpm}"/>')
    elif held_bar is not None and b == held_bar + 1:
        parts.append(f'<sound tempo="{bpm}"/>')
    if b in sections:
        parts.append(direction_xml(f"<rehearsal>{sections[b]}</rehearsal>", "above", 1))
    for chord in song.chords:
        if chord.step // bar == b:
            parts.append(harmony_xml(chord, chord.step % bar))

    line = {} if b == held_bar else hands_line(grid, b, bar)
    if b == held_bar:
        parts.append(
            note_xml(
                grid[b * bar]["R"],
                RIGHT,
                bar,
                "whole",
                notations='<notations><fermata type="upright"/></notations>',
                flats=fifths(song.config["score"]["key"]) < 0,
            )
        )
    elif line:
        parts.append(line_xml(line, bar, fifths(song.config["score"]["key"]) < 0))
    else:
        parts.append(hand_xml(grid, stops, b, "R", song))
    parts.append(f"<backup><duration>{bar}</duration></backup>")
    for i in range(bar):
        if b * bar + i in marks:
            for kind in marks[b * bar + i]:
                parts.append(pedal_xml(kind, i))
    if line:
        staff, voice = LEFT
        parts.append(
            f'<note print-object="no"><rest/><duration>{bar}</duration>'
            f"<voice>{voice}</voice><staff>{staff}</staff></note>"
        )
    else:
        parts.append(hand_xml(grid, stops, b, "L", song))
    parts.append("</measure>")
    return "".join(parts)


def engrave(song: Song) -> int:
    """Write <id>.musicxml from <id>.mid."""
    grid, stops, pedal, held_bar, held_bpm, n_bars = read_midi(str(song.hands_mid), song.grid, song.tempos)
    for chord in song.chords:
        if chord.step // song.grid >= n_bars:
            raise ValueError(f"chord {chord.symbol} is in bar {chord.step // song.grid + 1}, past the last bar")
    marks = pedal_marks(pedal)
    given = {int(x["bar"]) - 1: str(x["name"]) for x in song.config["score"].get("section", [])}
    lines, sections = section_layout(given, n_bars) if given else phrase_layout(grid, held_bar, n_bars, song.grid)
    clefs = [left_clef(grid, b, song.grid) for b in range(n_bars)]
    measures = [
        measure_xml(b, grid, stops, marks, held_bar, held_bpm, clefs, lines, sections, song) for b in range(n_bars)
    ]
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
