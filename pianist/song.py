"""A song's folder: its settings in song.toml, its inputs and everything generated from them."""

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
