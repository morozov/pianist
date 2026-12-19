"""Audio to notes with ByteDance's high-resolution piano transcription model."""

import mido

from .song import Song


def transcribe(song: Song) -> None:
    """Write transcription.mid from the song's audio: one track with notes and sustain pedal."""
    import librosa
    from piano_transcription_inference import PianoTranscription, sample_rate

    audio, _ = librosa.load(str(song.audio), sr=sample_rate, mono=True)
    PianoTranscription(device="cpu").transcribe(audio, str(song.transcription))
    label(song)


def label(song: Song) -> None:
    """Put the song's title and composer at the start of transcription.mid's first track."""
    midi = mido.MidiFile(str(song.transcription), charset="utf-8")
    first = midi.tracks[0]
    kept = [m for m in first if not (m.is_meta and m.type in ("track_name", "text") and m.time == 0)]
    first[:] = [
        mido.MetaMessage("track_name", name=song.title, time=0),
        mido.MetaMessage("text", text=f"Composer: {song.artist}", time=0),
        *kept,
    ]
    midi.save(str(song.transcription))
