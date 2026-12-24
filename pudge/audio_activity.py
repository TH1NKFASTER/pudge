from __future__ import annotations

import os
import subprocess
from collections.abc import Iterable, Sequence
from typing import Any

import numpy as np

_RATE = 16_000
_STEP = _RATE // 100  # samples in 10 ms
_QUIETEST = -120
# The voice is measured in blocks of half a minute; what is this far below it is no speech any more.
_BLOCK = 3_000
_BELOW_VOICE = 33.0
_LEAST_GAP = 12
_CLICK = 5
_BREATH, _BREATH_BELOW_VOICE = 60, 20.0


def merge_activity_regions(
    regions: Iterable[dict[str, Any]],
    *,
    bridge_seconds: float = 0.12,
) -> list[dict[str, float]]:
    """Normalize and merge neighboring speech regions."""

    normalized: list[tuple[float, float]] = []
    for row in regions:
        if not isinstance(row, dict):
            continue
        try:
            start = max(0.0, float(row.get("start") or 0.0))
            end = max(start, float(row.get("end") or start))
        except (TypeError, ValueError):
            continue
        if end - start >= 0.02:
            normalized.append((start, end))
    normalized.sort()
    merged: list[list[float]] = []
    for start, end in normalized:
        if merged and start <= merged[-1][1] + max(0.0, float(bridge_seconds)):
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [{"start": round(start, 3), "end": round(end, 3)} for start, end in merged]


def has_pauses(regions: Sequence[dict[str, float]]) -> bool:
    """Whether the silences of a reading were found: a narrator stops some 20 times a minute, and
    with music under the voice there is none to measure."""
    if len(regions) < 2:
        return False
    stops = sum(after["start"] - before["end"] >= 0.25 for before, after in zip(regions, regions[1:]))
    return stops * 60.0 >= 4.0 * (regions[-1]["end"] - regions[0]["start"])


def loudness(path: str | os.PathLike[str], ffmpeg: str) -> np.ndarray:
    """The level of an audio file in steps of 10 ms (dB below full scale, int8), decoded as fast
    as ffmpeg can: seconds for an audiobook of eight hours."""
    process = subprocess.Popen(
        [ffmpeg, "-v", "quiet", "-nostdin", "-i", os.fspath(path), "-vn"]
        + ["-ac", "1", "-ar", str(_RATE), "-f", "s16le", "-"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    assert process.stdout is not None
    pieces: list[np.ndarray] = []
    rest = b""
    try:
        while raw := process.stdout.read(_STEP * 2 * 6_000):
            raw = rest + raw
            steps = len(raw) // (_STEP * 2)
            rest = raw[steps * _STEP * 2 :]
            samples = np.frombuffer(raw[: steps * _STEP * 2], "<i2").reshape(steps, _STEP) / np.float32(32768)
            level = 20.0 * np.log10(np.sqrt((samples * samples).mean(axis=1)) + 1e-6)
            pieces.append(np.clip(level, _QUIETEST, 0).astype(np.int8))
    finally:
        process.stdout.close()
        if process.poll() is None:
            process.terminate()
        process.wait()
    return np.concatenate(pieces) if pieces else np.empty(0, np.int8)


def book_loudness(files: Sequence[dict[str, Any]], ffmpeg: str) -> np.ndarray | None:
    """``loudness`` of an audiobook's files on the book's own clock; None when one cannot be read
    to its end (a silence that is none would hold the text for minutes)."""
    total = round(max((float(row["end"]) for row in files), default=0.0) * 100)
    levels = np.full(total, _QUIETEST, np.int8)
    for row in files:
        start, end = float(row["start"]), float(row["end"])
        if end <= start:
            continue
        part = loudness(str(row["path"]), ffmpeg)
        if len(part) < (end - start) * 98 - 200:
            return None
        at = round(start * 100)
        part = part[: max(0, round(end * 100) - at)]
        levels[at : at + len(part)] = part
    return levels if total else None


def speech_regions(levels: np.ndarray) -> list[dict[str, float]]:
    """Where somebody speaks, in seconds. The limit follows the reading: far enough below the voice
    for its quietest sounds, above the room's own noise, and a breath in a pause is no speech."""
    curve = np.asarray(levels, dtype=np.float32)
    count = len(curve)
    if not count:
        return []
    blocks = (count + _BLOCK - 1) // _BLOCK
    around = [curve[max(0, (index - 1) * _BLOCK) : (index + 2) * _BLOCK] for index in range(blocks)]
    noise = np.array([np.percentile(part, 5) for part in around])
    voice = np.array([np.percentile(part, 90) for part in around])
    # A block of silence or music alone has no voice to measure: about the book's own.
    voice = np.maximum(voice, float(np.median(voice)) - 12.0)
    middles = (np.arange(blocks) + 0.5) * _BLOCK
    steps = np.arange(count)
    low, high = np.interp(steps, middles, noise), np.interp(steps, middles, voice)
    loud = curve >= np.minimum(high - 18.0, np.maximum(low + 8.0, high - _BELOW_VOICE))
    edges = np.flatnonzero(np.diff(np.concatenate(([0], loud.astype(np.int8), [0]))))
    spans: list[list[int]] = []
    for start, end in zip(edges[::2].tolist(), edges[1::2].tolist()):
        if spans and start - spans[-1][1] < _LEAST_GAP:
            spans[-1][1] = end
        else:
            spans.append([start, end])
    return [
        {"start": round(start / 100, 3), "end": round(end / 100, 3)}
        for start, end in spans
        if end - start >= _CLICK
        and not (end - start < _BREATH and curve[start:end].max() < high[start] - _BREATH_BELOW_VOICE)
    ]
