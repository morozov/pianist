"""The pianist command: run the pipeline for a song, build the site, or serve it locally."""

import argparse
import functools
import http.server
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from .song import Song

SONGS = Path(__file__).resolve().parent.parent / "songs"


def _song(name: str) -> Song:
    return Song.load(SONGS / name)


def fetch(song: Song) -> None:
    from . import video

    video.fetch(song)


def transcribe(song: Song) -> None:
    from . import transcribe as t

    t.transcribe(song)


def track(song: Song) -> None:
    from . import video

    video.track(song)


def hands(song: Song) -> None:
    from . import hands as h

    right, left = h.assign(song)
    print(f"{right} right-hand notes, {left} left-hand notes")


def score(song: Song) -> None:
    from . import engrave, quantize

    notes, bars, pedals = quantize.quantize_song(song)
    engrave.engrave(song)
    mscore = shutil.which("mscore")
    if mscore:
        subprocess.run([mscore, "-o", str(song.pdf), str(song.musicxml)], check=True, capture_output=True)
        engrave.label_pdf(song)
    else:
        print("mscore not found: skipped the PDF (install MuseScore to make it)")
    print(f"{notes} notes, {bars} bars, {pedals} pedal presses")


def fingering(song: Song) -> None:
    from . import fingering as f

    notes, fixed, kept = f.fingering(song)
    print(f"{notes} notes fingered; {kept} of {fixed} fixed fingers kept")


def player(song: Song) -> None:
    from . import player_data

    notes, positions = player_data.write(song)
    print(f"song.json: {notes} notes, {positions} hand positions")


# Steps in pipeline order. Each reads what the steps before it wrote.
STEPS: dict[str, Callable[[Song], None]] = {
    "fetch": fetch,
    "transcribe": transcribe,
    "track": track,
    "hands": hands,
    "score": score,
    "fingering": fingering,
    "player": player,
}
HELP = {
    "fetch": "download the performance video and its audio into the song's cache/",
    "transcribe": "cache/audio.wav -> transcription.mid",
    "track": "video -> tracking.npz and keyboard.json",
    "hands": "transcription, and tracking for a video song -> cache/performed.mid, one track per hand",
    "score": "performed notes -> <id>.mid, <id>-both-hands.mid, <id>.musicxml, <id>.pdf",
    "fingering": "video readings, pins and PianoPlayer -> fingering.json",
    "player": "<id>.mid and fingering.json -> song.json",
}
# The steps that run from committed files alone, without the video or the audio.
FROM_COMMITTED = ["hands", "score", "fingering", "player"]


def main() -> None:
    parser = argparse.ArgumentParser(prog="pianist", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, step in STEPS.items():
        sub.add_parser(name, help=HELP[name]).add_argument("song", help="folder name under songs/")
    sep = sub.add_parser("separate", help="a full recording -> its piano part in the song's cache/audio.wav")
    sep.add_argument("song")
    sep.add_argument("recording")
    build = sub.add_parser("build", help="steps " + " -> ".join(FROM_COMMITTED) + " for a song")
    build.add_argument("song")
    gp = sub.add_parser("guitarpro", help="write <id>.gp from a .gp Guitar Pro saved after importing <id>.musicxml")
    gp.add_argument("song")
    gp.add_argument("saved_gp")
    site = sub.add_parser("site", help="assemble the web site")
    site.add_argument("out", nargs="?", default="_site")
    single = sub.add_parser("single-file", help="write one song's player as a single HTML file")
    single.add_argument("song")
    single.add_argument("out")
    serve = sub.add_parser("serve", help="assemble the site and serve it on localhost")
    serve.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    if args.command in ("fetch", "track") and not _song(args.song).has_video:
        parser.error(f"{args.song} has no performance video: it starts from a recording, with separate")
    if args.command in STEPS:
        STEPS[args.command](_song(args.song))
    elif args.command == "separate":
        from . import separate

        try:
            separate.separate(_song(args.song), args.recording)
        except FileNotFoundError as e:
            parser.error(str(e))
    elif args.command == "build":
        song = _song(args.song)
        for name in FROM_COMMITTED:
            STEPS[name](song)
    elif args.command == "guitarpro":
        from . import guitarpro

        print(f"{guitarpro.write_pedal(_song(args.song), args.saved_gp)} pedal presses written")
    elif args.command == "single-file":
        from . import site as s

        s.single_file(_song(args.song), args.out)
    else:
        from . import site as s

        out = args.out if args.command == "site" else "_site"
        try:
            print("songs:", ", ".join(s.build(out)))
        except ValueError as e:
            parser.error(str(e))
        if args.command == "serve":
            handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=out)
            print(f"http://localhost:{args.port}/")
            http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler).serve_forever()


if __name__ == "__main__":
    main()
