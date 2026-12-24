"""A subtitle line's moment in its episode for a study card: the frame and the spoken line.

A word added to a Jiten deck from the iPhone's player carries where its line is (episode, start
and end on the video's clock, the paused moment). The Mac has the video, so it cuts both with
ffmpeg: a JPEG of the frame and an MP3 of the Japanese track. Jiten keeps them on the card (Jiten+).
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# A line's audio starts a little before it and ends a little after: subtitle times are tight.
LEAD_SECONDS = 0.2
TAIL_SECONDS = 0.3
MAX_LINE_MS = 20_000
FRAME_WIDTH = 1280
_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class SubtitleClip:
    episode_id: int
    start_ms: int
    end_ms: int
    at_ms: int


def parse(value: Any) -> SubtitleClip | None:
    """The phone's ``{"episodeId", "startMs", "endMs", "atMs"}``; None for anything unusable."""
    if not isinstance(value, dict):
        return None
    try:
        episode, start, end = (int(value[key]) for key in ("episodeId", "startMs", "endMs"))
        at = int(value.get("atMs", -1))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if episode <= 0 or start < 0 or end <= start:
        return None
    end = min(end, start + MAX_LINE_MS)
    # The frame the user paused on; outside the line (a sign, a held line) its middle.
    return SubtitleClip(episode, start, end, at if start <= at <= end else (start + end) // 2)


def frame_command(ffmpeg: str, video: Path, clip: SubtitleClip) -> list[str]:
    return [
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-ss",
        f"{clip.at_ms / 1000:.3f}",
        "-i",
        str(video),
        # V, not v: an attached cover is no picture of the episode.
        "-map",
        "0:V:0",
        "-frames:v",
        "1",
        "-vf",
        f"scale='min({FRAME_WIDTH},iw)':-2",
        "-pix_fmt",
        "yuvj420p",
        "-c:v",
        "mjpeg",
        "-q:v",
        "4",
        "-f",
        "image2pipe",
        "pipe:1",
    ]


def audio_command(ffmpeg: str, video: Path, clip: SubtitleClip, stream: int) -> list[str]:
    start = max(0.0, clip.start_ms / 1000 - LEAD_SECONDS)
    seconds = clip.end_ms / 1000 + TAIL_SECONDS - start
    return [
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{seconds:.3f}",
        "-i",
        str(video),
        "-map",
        f"0:{stream}",
        "-vn",
        "-sn",
        "-ac",
        "1",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "96k",
        "-f",
        "mp3",
        "pipe:1",
    ]


def _output(command: list[str], run: Callable[..., Any]) -> bytes:
    try:
        completed = run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return b""
    return bytes(completed.stdout or b"") if completed.returncode == 0 else b""


def cut(
    video: Path,
    clip: SubtitleClip,
    *,
    ffmpeg: str,
    ffprobe: str,
    kinds: tuple[str, ...] = ("image", "audio"),
    run: Callable[..., Any] = subprocess.run,
) -> dict[str, bytes]:
    """{"image": JPEG, "audio": MP3} of the clip; a part ffmpeg could not make is left out."""
    from .subtitles.stt import _select_japanese_audio_stream

    result: dict[str, bytes] = {}
    if "image" in kinds and (image := _output(frame_command(ffmpeg, video, clip), run)):
        result["image"] = image
    if "audio" in kinds:
        stream, _details = _select_japanese_audio_stream(video, ffprobe)
        if stream is not None and (audio := _output(audio_command(ffmpeg, video, clip, stream), run)):
            result["audio"] = audio
    return result
