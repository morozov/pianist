"""The performance video: download, hand tracking, and the keyboard's position in the picture.

Keys are measured in key units along the keyboard: 0 is the left edge of C2
and each white key is 1 wide. Depth runs from the back of the black keys (0)
to their front (1).
"""

import json
import subprocess
import urllib.request
from typing import Any

import numpy as np
import numpy.typing as npt

from .song import Song

HAND_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
)
FINGERTIPS = [4, 8, 12, 16, 20]  # thumb to little finger
WRIST = 0
_UNIT = {0: 0.5, 1: 1, 2: 1.5, 3: 2, 4: 2.5, 5: 3.5, 6: 4, 7: 4.5, 8: 5, 9: 5.5, 10: 6, 11: 6.5}


def key_unit(pitch: int) -> float:
    """Center of a key along the keyboard, in key units."""
    return 7 * (pitch // 12 - 3) + _UNIT[pitch % 12]


def fetch(song: Song) -> None:
    """Download the video (at most 720p) and its audio as mono 44.1 kHz WAV into the song's cache."""
    url = song.config["song"]["video"]
    subprocess.run(
        ["yt-dlp", "-q", "-f", "bv*[height<=720][ext=mp4]", "-o", str(song.video), "--force-overwrites", url],
        check=True,
    )
    audio_m4a = song.cache("audio.m4a")
    subprocess.run(["yt-dlp", "-q", "-f", "ba[ext=m4a]", "-o", str(audio_m4a), "--force-overwrites", url], check=True)
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-i", str(audio_m4a), "-ac", "1", "-ar", "44100", str(song.audio)],
        check=True,
    )


def track(song: Song) -> None:
    """Track both hands in every frame; write tracking.npz and keyboard.json.

    tracking.npz holds the 21 hand landmarks per hand per frame in pixels (NaN
    where a hand was not found) and the frame rate.
    """
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    model = song.cache("hand_landmarker.task")
    if not model.exists():
        urllib.request.urlretrieve(HAND_MODEL_URL, model)
    detector = vision.HandLandmarker.create_from_options(
        vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=0.3,
            min_tracking_confidence=0.3,
        )
    )
    cap = cv2.VideoCapture(str(song.video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    landmarks: list[npt.NDArray[np.float32]] = []
    samples: list[npt.NDArray[np.uint8]] = []
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if i % 15 == 0:
            samples.append(frame)
        found = detector.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), int(i * 1000 / fps)
        )
        hands = np.full((2, 21, 2), np.nan, np.float32)
        for h, points in enumerate(found.hand_landmarks[:2]):
            hands[h] = [[p.x * frame.shape[1], p.y * frame.shape[0]] for p in points]
        landmarks.append(hands)
        i += 1
    np.savez_compressed(song.tracking, landmarks=np.stack(landmarks), fps=fps)
    # The median of frames sampled across the video shows the keyboard without the hands.
    keyboard_map(song, np.median(np.stack(samples), axis=0).astype(np.uint8))


def keyboard_map(song: Song, keyboard_image: npt.NDArray[np.uint8]) -> None:
    """Fit the perspective from the picture to key units from the black keys; write keyboard.json.

    song.toml lists, under [keyboard] black_keys, the key unit of each black key
    as numbered by detection order from left to right.
    """
    import cv2

    hsv = cv2.cvtColor(keyboard_image, cv2.COLOR_BGR2HSV)
    dark = ((hsv[..., 2] < 100) & (hsv[..., 1] < 90)).astype(np.uint8) * 255
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
    keys: list[tuple[float, ...]] = []
    for k in range(1, count):
        if stats[k][4] < 250:
            continue
        pts = np.column_stack(np.nonzero(labels == k))[:, ::-1].astype(np.float32)
        (cx, _), (w, h), _ = cv2.minAreaRect(pts)
        length, width = max(w, h), min(w, h)
        if length > 3 * width and 60 < length < 220 and width < 40:
            mean = pts.mean(0)
            axis = np.linalg.svd(pts - mean, full_matrices=False)[2][0]
            axis = axis if axis[1] >= 0 else -axis
            along = (pts - mean) @ axis
            keys.append((cx, *(mean + axis * along.min()), *(mean + axis * along.max())))
    keys.sort()
    src: list[tuple[float, ...]] = []
    dst: list[list[float]] = []
    for index, unit in song.config["keyboard"]["black_keys"].items():
        key = keys[int(index)]
        src += [key[1:3], key[3:5]]
        dst += [[unit, 0], [unit, 1]]
    matrix, _ = cv2.findHomography(np.asarray(src, np.float32), np.asarray(dst, np.float32), cv2.RANSAC, 0.15)
    keyboard = {"title": song.title, "artist": song.artist, "to_key_units": matrix.tolist()}
    song.keyboard.write_text(json.dumps(keyboard, indent=1) + "\n")


def load(song: Song) -> tuple[npt.NDArray[np.float64], float]:
    """Return per-frame hand landmarks in key units as (frames, hand, landmark, xy) and the frame rate.

    Hand 0 is the left hand: the one whose wrist is further left on the keyboard.
    """
    tracked: Any = np.load(song.tracking)
    matrix = np.array(json.loads(song.keyboard.read_text())["to_key_units"])
    pixels: npt.NDArray[np.float64] = tracked["landmarks"].astype(np.float64)
    flat = pixels.reshape(-1, 2) @ matrix[:, :2].T + matrix[:, 2]
    units = (flat[:, :2] / flat[:, 2:]).reshape(pixels.shape)
    swapped = units[:, 0, WRIST, 0] > units[:, 1, WRIST, 0]
    units[swapped] = units[swapped][:, ::-1]
    return units, float(tracked["fps"])


def frame_at(song: Song, seconds: float, fps: float) -> int:
    """Frame index showing what the audio plays at `seconds`."""
    return int(round((seconds + song.config["video"]["offset"]) * fps))
