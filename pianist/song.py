"""A song's folder: its settings in song.toml, its inputs and everything generated from them."""

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(pitch: int) -> str:
    return NOTE_NAMES[pitch % 12] + str(pitch // 12 - 1)


def note_pitch(name: str) -> int:
    """MIDI pitch of a name such as "E4" or "F#5"."""
    letter, octave = name[:-1], int(name[-1])
    return NOTE_NAMES.index(letter) + 12 * (octave + 1)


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
