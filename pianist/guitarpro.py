"""Write the song's sustain pedal into a Guitar Pro 8 file.

Guitar Pro drops pedal marks when it imports MusicXML. It keeps the pedal as
track automation: a SustainPedal entry per press or release, with the bar
index, the position inside the bar as a fraction of the bar, and the value
"0 1" for pedal down or "0 3" for pedal up. This script reads the pedal events
from <id>.mid, replaces any SustainPedal automation in a .gp file that Guitar
Pro saved after importing <id>.musicxml, and writes the result as <id>.gp.
"""

import re
import zipfile
from pathlib import Path

import mido

from .song import Song

DOWN, UP = "0 1", "0 3"
PedalEvent = tuple[int, float, str]  # bar, position in the bar as a fraction of it, value


def pedal_events(midi_path: str) -> list[PedalEvent]:
    """Return (bar, position, value) for each pedal press and release in the right-hand track."""
    mid = mido.MidiFile(midi_path)
    bar_ticks = mid.ticks_per_beat * 4
    events: list[PedalEvent] = []
    for track in mid.tracks:
        if track.name != "Right Hand":
            continue
        now = 0
        for msg in track:
            now += msg.time
            if msg.type == "control_change" and msg.control == 64:
                bar, offset = divmod(now, bar_ticks)
                events.append((bar, offset / bar_ticks, DOWN if msg.value >= 64 else UP))
    return events


def automation_xml(bar: int, position: float, value: str) -> str:
    return (
        "<Automation>\n<Type>SustainPedal</Type>\n<Linear>false</Linear>\n"
        f"<Bar>{bar}</Bar>\n<Position>{position:g}</Position>\n<Visible>true</Visible>\n"
        f"<Value>{value}</Value>\n</Automation>\n"
    )


def rewrite_score(gpif: str, events: list[PedalEvent]) -> str:
    gpif = re.sub(r"<Automation>\s*<Type>SustainPedal</Type>.*?</Automation>\s*", "", gpif, flags=re.S)
    track_automations = re.search(r"(<Track [^>]*>.*?<Automations>\s*)(.*?)(</Automations>)", gpif, re.S)
    if not track_automations:
        raise ValueError("the .gp file has no <Automations> block in its track")
    added = "".join(automation_xml(*e) for e in events)
    start, end = track_automations.span(2)
    return gpif[:end] + added + gpif[end:]


def write_pedal(song: Song, saved_gp: str | Path) -> int:
    """Write <id>.gp: the Guitar Pro file `saved_gp` with the song's pedal as automation."""
    events = pedal_events(str(song.hands_mid))
    with zipfile.ZipFile(saved_gp) as src, zipfile.ZipFile(song.path(f"{song.id}.gp"), "w") as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "Content/score.gpif":
                data = rewrite_score(data.decode("utf-8"), events).encode("utf-8")
            dst.writestr(info, data, compress_type=info.compress_type)
    return sum(1 for e in events if e[2] == DOWN)
