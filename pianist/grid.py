"""Track a drifting eighth-note grid through note onsets."""

from collections.abc import Callable, Iterable
from typing import Any

import numpy as np
import numpy.typing as npt

STEP = 0.2297
CHORD = 0.04
SMOOTH = 6


def track(
    onsets: Iterable[float],
) -> tuple[
    npt.NDArray[np.float64], npt.NDArray[np.int_], Callable[[npt.NDArray[Any] | float], npt.NDArray[np.float64]]
]:
    """Return the grid index of each onset and a function mapping index to seconds.

    Indices are counted from one onset to the next, using the recent eighth-note
    length, so a tempo drift never skips or doubles a grid line. The returned
    mapping is a local linear fit over neighboring indices, which follows the
    player's tempo but irons out the timing jitter of single notes.
    """
    points = np.asarray(sorted(onsets), float)
    idx = np.zeros(len(points), int)
    step = STEP
    for i in range(1, len(points)):
        gap = points[i] - points[i - 1]
        if gap < CHORD:
            idx[i] = idx[i - 1]
            continue
        n = max(1, int(round(gap / step)))
        idx[i] = idx[i - 1] + n
        step = 0.8 * step + 0.2 * gap / n

    def fit(k: float) -> float:
        near = np.abs(idx - k) <= SMOOTH
        a = np.vstack([idx[near], np.ones(near.sum())]).T
        slope, icpt = np.linalg.lstsq(a, points[near], rcond=None)[0]
        return float(slope * k + icpt)

    ks = np.arange(idx.min() - 16, idx.max() + 17)
    times = np.maximum.accumulate(
        np.array([fit(np.clip(k, idx.min(), idx.max())) + (k - np.clip(k, idx.min(), idx.max())) * STEP for k in ks])
    )

    def at(k: npt.NDArray[Any] | float) -> npt.NDArray[np.float64]:
        return np.asarray(np.interp(k, ks, times), dtype=np.float64)

    return points, idx, at
