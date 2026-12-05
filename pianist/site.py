"""The web site: the player plus every song's song.json, and a single-file page for one song."""

import json
import shutil
from pathlib import Path

from .song import Song

ROOT = Path(__file__).resolve().parent.parent
PLAYER = ROOT / "player"
SONGS = ROOT / "songs"
MARKER = ".pianist-site"  # written into every built site; only a folder holding it is ever cleared


def build(out: str | Path) -> list[str]:
    """Write the static site to `out`: index.html, player.js, songs/index.json and songs/<id>/song.json.

    `out` must be a new or empty folder, or a site this function built before,
    which it replaces. Any other existing folder raises ValueError.
    """
    site = Path(out)
    if site.exists():
        if (site / MARKER).is_file():
            shutil.rmtree(site)
        elif any(site.iterdir()):
            raise ValueError(f"{site} is not empty and was not built by pianist; choose another folder")
    (site / "songs").mkdir(parents=True, exist_ok=True)
    (site / MARKER).touch()
    for name in ("index.html", "player.js"):
        shutil.copy(PLAYER / name, site / name)
    listing: list[dict[str, str]] = []
    for folder in sorted(p for p in SONGS.iterdir() if (p / "song.json").exists()):
        data = json.loads((folder / "song.json").read_text())
        (site / "songs" / folder.name).mkdir()
        shutil.copy(folder / "song.json", site / "songs" / folder.name / "song.json")
        listing.append({"id": folder.name, "title": data["title"], "artist": data["artist"]})
    (site / "songs" / "index.json").write_text(json.dumps(listing, indent=1) + "\n")
    return [s["id"] for s in listing]


def single_file(song: Song, out: str | Path) -> None:
    """Write one song's player as a single HTML file with the song data and script inline."""
    page = (PLAYER / "index.html").read_text()
    script = (PLAYER / "player.js").read_text()
    data = song.song_json.read_text().strip()
    inline = f"<script>window.PIANIST_SONG = {data};</script>\n<script>\n{script}</script>"
    Path(out).write_text(page.replace('<script src="player.js"></script>', inline))
