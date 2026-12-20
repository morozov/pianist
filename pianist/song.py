"""A song's folder: its settings in song.toml, its inputs and everything generated from them."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(pitch: int) -> str:
    return NOTE_NAMES[pitch % 12] + str(pitch // 12 - 1)


def note_pitch(name: str) -> int:
    """MIDI pitch of a name such as "E4", "F#5" or "Bb3"."""
    letter, octave = name[:-1], int(name[-1])
    if letter.endswith("b"):
        return NOTE_NAMES.index(letter[0]) - 1 + 12 * (octave + 1)
    return NOTE_NAMES.index(letter) + 12 * (octave + 1)


# A chord symbol's quality, by the suffix written after its root: the MusicXML kind.
QUALITIES = {"": "major", "m": "minor", "7": "dominant", "m7": "minor-seventh"}

LETTERS = "CDEFGAB"
NATURAL = [0, 2, 4, 5, 7, 9, 11]  # pitch class of each letter
# Semitones from the tonic to each degree: the major scale, and the natural minor.
SCALES = {"major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10]}
ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii"]


@dataclass(frozen=True)
class Chord:
    """A chord from grid step `step`: its roman numeral in the song's key and the chord symbol it spells.

    Root and bass are note names such as "Bb" or "F#"; quality is a key of QUALITIES.
    """

    step: int
    numeral: str
    root: str
    quality: str
    bass: str | None

    @property
    def symbol(self) -> str:
        """The chord symbol as printed, with ♭ and ♯: "B♭m/A♭"."""
        text = self.root + self.quality + (f"/{self.bass}" if self.bass else "")
        return text.replace("b", "♭").replace("#", "♯")


def degree_name(key: str, degree: int, shift: int = 0) -> str:
    """The note name of a degree of a key such as "Bbm", from 1, raised or lowered by `shift` semitones.

    Minor keys count their degrees in the natural minor scale.
    """
    minor = key.endswith("m")
    tonic = key[:-1] if minor else key
    tonic_pc = NATURAL[LETTERS.index(tonic[0])] + {"b": -1, "#": 1}.get(tonic[1:], 0)
    letter = LETTERS[(LETTERS.index(tonic[0]) + degree - 1) % 7]
    pc = tonic_pc + SCALES["minor" if minor else "major"][degree - 1] + shift
    alter = (pc - NATURAL[LETTERS.index(letter)] + 6) % 12 - 6
    return letter + ("b" * -alter if alter < 0 else "#" * alter)


def parse_numeral(numeral: str, key: str, step: int) -> Chord:
    """The chord a roman numeral such as "VII", "iv", "V7" or "i/7" names in `key`, from grid step `step`.

    An uppercase numeral is a major chord and a lowercase one a minor chord; a 7
    after it adds the minor seventh. A "b" or "#" before it lowers or raises the
    root. "/" and a degree, itself with an optional "b" or "#", put that degree in the bass.
    A numeral whose root or bass would take a double flat or a double sharp is an error.
    """
    found = re.fullmatch(r"([b#]?)([ivIV]+)(7?)(?:/([b#]?)([1-7]))?", numeral)
    roman = found[2] if found else ""
    if found is None or roman.lower() not in ROMAN or roman not in (roman.lower(), roman.upper()):
        raise ValueError(f"unknown roman numeral {numeral!r}")
    shift = {"b": -1, "#": 1, "": 0}
    minor = roman.islower()
    quality = ("m" if minor else "") + found[3]
    root = degree_name(key, ROMAN.index(roman.lower()) + 1, shift[found[1]])
    bass = degree_name(key, int(found[5]), shift[found[4]]) if found[5] else None
    if any(len(name) > 2 for name in (root, bass) if name):
        raise ValueError(f"roman numeral {numeral!r} in {key} needs a double flat or sharp")
    shown = (
        (found[1] + roman + found[3] + (f"/{found[4]}{found[5]}" if found[5] else ""))
        .replace("b", "♭")
        .replace("#", "♯")
    )
    return Chord(step, shown, root, quality, bass)


@dataclass(frozen=True)
class Stretch:
    """Part of a recording at one exact tempo: step `first` starts at `start` seconds, each step lasting `step`."""

    first: int
    start: float
    step: float


@dataclass
class Song:
    """One song: settings from songs/<id>/song.toml and the paths of its files.

    Committed files sit in the song folder. Large downloads and scratch output
    go to its cache/ folder, which is not committed.
    """

    folder: Path
    config: dict[str, Any]

    @property
    def title(self) -> str:
        return str(self.config["song"]["title"])

    @property
    def artist(self) -> str:
        return str(self.config["song"]["artist"])

    @property
    def has_video(self) -> bool:
        """True for a song taken from a performance video, False for one taken from a recording alone."""
        return "video" in self.config

    @property
    def grid(self) -> int:
        """Grid steps per 4/4 bar: 8 for an eighth-note grid, 16 for a sixteenth-note grid."""
        return int(self.config["score"].get("grid", 8))

    @property
    def stretches(self) -> list[Stretch]:
        """The recording's stretches at one exact tempo, in order: [recording] and each [[recording.change]].

        Each sets its tempo `bpm` and the second `start` at which its first
        bar starts; a change also names that bar, from 1.
        """
        recording = self.config["recording"]
        per_beat = self.grid // 4
        return [
            Stretch((int(t.get("bar", 1)) - 1) * self.grid, float(t["start"]), 60 / float(t["bpm"]) / per_beat)
            for t in [recording, *recording.get("change", [])]
        ]

    @property
    def tempos(self) -> dict[int, int]:
        """The score's tempo by the bar it starts on, from 0: [score] bpm and each [[score.change]]."""
        score = self.config["score"]
        return {0: int(score["bpm"])} | {int(c["bar"]) - 1: int(c["bpm"]) for c in score.get("change", [])}

    @property
    def chords(self) -> list[Chord]:
        """The chords in [score] chord, in order. Each holds until the next.

        Each entry names its bar from 1, its beat from 1 (1 when left out) and
        its roman numeral in [score] key, read by parse_numeral.
        Two entries on one beat, or entries out of order, are an error.
        """
        chords: list[Chord] = []
        key = self.config["score"]["key"]
        for c in self.config["score"].get("chord", []):
            bar, beat, numeral = c["bar"], c.get("beat", 1), c["numeral"]
            if type(bar) is not int or bar < 1:
                raise ValueError(f"chord {numeral!r}: bar {bar} is not a whole number from 1")
            if type(beat) is not int or not 1 <= beat <= 4:
                raise ValueError(f"chord {numeral!r} in bar {bar}: beat {beat} is not a whole number from 1 to 4")
            step = (bar - 1) * self.grid + (beat - 1) * (self.grid // 4)
            if chords and step <= chords[-1].step:
                raise ValueError(f"chord {numeral!r} in bar {bar} is not after the chord before it")
            chords.append(parse_numeral(str(numeral), key, step))
        return chords

    @property
    def held_hands(self) -> str:
        """The hands written as held, each note lasting until the hand plays again; the others as struck."""
        return "".join(self.config["score"].get("held", ["L"]))

    @classmethod
    def load(cls, folder: str | Path) -> "Song":
        path = Path(folder)
        with open(path / "song.toml", "rb") as f:
            return cls(path, tomllib.load(f))

    @property
    def id(self) -> str:
        return self.folder.name

    def path(self, name: str) -> Path:
        return self.folder / name

    def cache(self, name: str) -> Path:
        (self.folder / "cache").mkdir(exist_ok=True)
        return self.folder / "cache" / name

    # committed files
    @property
    def transcription(self) -> Path:
        return self.path("transcription.mid")

    @property
    def tracking(self) -> Path:
        return self.path("tracking.npz")

    @property
    def keyboard(self) -> Path:
        return self.path("keyboard.json")

    @property
    def hands_mid(self) -> Path:
        return self.path(f"{self.id}.mid")

    @property
    def both_hands_mid(self) -> Path:
        return self.path(f"{self.id}-both-hands.mid")

    @property
    def musicxml(self) -> Path:
        return self.path(f"{self.id}.musicxml")

    @property
    def pdf(self) -> Path:
        return self.path(f"{self.id}.pdf")

    @property
    def fingering(self) -> Path:
        return self.path("fingering.json")

    @property
    def song_json(self) -> Path:
        return self.path("song.json")

    # not committed
    @property
    def video(self) -> Path:
        return self.cache("video.mp4")

    @property
    def audio(self) -> Path:
        return self.cache("audio.wav")

    @property
    def performed_mid(self) -> Path:
        return self.cache("performed.mid")
