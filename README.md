# pianist

Pianist turns a piano performance into practice material:

- a falling-notes player that shows each hand's position on the keyboard, with one color per finger;
- MIDI with one track per hand;
- sheet music as MusicXML and PDF.

The notes come from the recording, through ByteDance's piano transcription model. A song starts from one of two sources:

- a video of a solo piano performance: each note's hand and finger come from the video, through MediaPipe hand tracking, and PianoPlayer fills in the fingers the video does not show clearly;
- a studio recording: Demucs separates the piano part from the other instruments, unless the recording is the keys part of a multitrack already. The hands are split by reach, and PianoPlayer chooses every finger.

## Player

The player is a static page in `player/`. It loads a song's `song.json`. With a MIDI keyboard connected, practice mode waits until you play each note of the hand you chose.

```bash
python -m pianist serve
```

This assembles the site into `_site/` and serves it at http://localhost:8765/. Add `?song=<id>` to the address to pick a song. Pushing to `main` deploys the site to GitHub Pages.

## Songs

Each song is a folder under `songs/`. Its `song.toml` holds where the song comes from, the score's grid and key, and every correction made by hand: notes to drop or merge, and fingers to pin. For a video song it also holds the video link, the picture-to-sound offset and the keyboard map. For a recording, it holds the recording's exact tempo and where bar 1 starts, plus each bar where the tempo changes. It can also name the score's sections and the bars where the right hand takes every note from a given key up. It can list the harmony as roman numerals in the score's key, such as `iv` or `V7`, each at the bar and beat where the chord changes. The score and the player spell each numeral as a chord symbol, and the player shows both. Name each chord by its function: follow the bass line, and leave a riff's pedal tones and a melody's passing tones out of the chord. Rerunning the pipeline keeps these corrections.

The folder also holds the files the pipeline made. They are committed so that a song can be rebuilt without the video:

| File | Made by | Holds |
| --- | --- | --- |
| `transcription.mid` | `transcribe` | the notes and pedal heard in the recording |
| `tracking.npz`, `keyboard.json` | `track` | for a video song: the hands in every frame, and where the keys are in the picture |
| `<id>.mid`, `<id>-both-hands.mid` | `score` | the music on the song's eighth- or sixteenth-note grid, by hand and in one track |
| `<id>.musicxml`, `<id>.pdf` | `score` | the sheet music |
| `fingering.json` | `fingering` | every note's finger, and whether it came from the video, a pin or PianoPlayer |
| `song.json` | `player` | what the player draws and plays |

## Pipeline

The pipeline needs Python 3.13 or later, FFmpeg, and MuseScore 4 for the PDF. The package has three groups of dependencies:

- `rebuild`: enough to rebuild a song from its committed files;
- `pipeline`: `rebuild` plus download, transcription and hand tracking;
- `separate`: Demucs, to separate the piano part from a full recording;
- `dev`: the checks.

```bash
python -m venv .venv
.venv/bin/pip install -e ".[pipeline,dev]"
```

To rebuild a song from its committed files:

```bash
.venv/bin/pianist build right-back
```

To start from the video, run each step in order. `fetch` downloads the video and its audio into the song's `cache/` folder, which is not committed.

```bash
.venv/bin/pianist fetch right-back
.venv/bin/pianist transcribe right-back
.venv/bin/pianist track right-back
.venv/bin/pianist build right-back
```

To start from a full recording, separate its piano part first. Demucs needs Python 3.13, so install it in an environment of its own and put that environment's `bin` on `PATH`. The recording itself stays out of the repository.

```bash
python3.13 -m venv .venv-demucs
.venv-demucs/bin/pip install ".[separate]"
PATH="$PWD/.venv-demucs/bin:$PATH" .venv/bin/pianist separate aleshka recording.mp3
.venv/bin/pianist transcribe aleshka
.venv/bin/pianist build aleshka
```

A keys part from a multitrack needs no separation. Convert it to mono 44.1 kHz WAV in the song's `cache/` folder and transcribe it:

```bash
ffmpeg -i keys.mp3 -map 0:a -ac 1 -ar 44100 songs/lithium/cache/audio.wav
.venv/bin/pianist transcribe lithium
.venv/bin/pianist build lithium
```

Guitar Pro drops the sustain pedal when it imports MusicXML. To get a Guitar Pro file with the pedal, import `<id>.musicxml` into Guitar Pro 8, save it as a `.gp` file, and run:

```bash
.venv/bin/pianist guitarpro right-back saved.gp
```

## Checks

```bash
make test
```

This runs mypy in strict mode, Ruff lint and format checks, and the tests. One test rebuilds every song from its committed files and requires each output to come out byte for byte as committed. CI runs the same checks on every push and pull request, and deploys the site only after they pass on `main`. To run the checks before each commit, install the hooks with `.venv/bin/pre-commit install`.

## Credits

"Right Back" is by Yuri Kane. The transcription in `songs/right-back/` is made from the piano cover performance at https://www.youtube.com/watch?v=82tcVr9NukQ.

«Алёшка» is by Руки Вверх!. The transcription in `songs/aleshka/` is made from the piano part of the original recording.

"Lithium" is by Evanescence. The transcription in `songs/lithium/` is made from the keys part of the official multitrack.

The MIT license covers the code, not the songs.
