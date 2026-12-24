"""Light novel <-> audiobook alignment in its own process.

The GUI process hands the inputs over in a JSON file and reads the result from
another one, so the alignment's CPU time and memory peak (tens of seconds and
~180 MB for a long book) stay out of the window process. The anchor chain is
kept in a small side file, so the chapter-start refinement pass (a second run on
the same texts) does not compute it again.

usage: python -m pudge.reading_audio_alignment_worker REQUEST.json RESULT.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


ACTIVITY_SCHEMA = "audiobook-activity-v2"


def _int_keys(value: Any) -> dict[int, Any] | None:
    if not isinstance(value, dict):
        return None
    return {int(key): rows for key, rows in value.items()}


def measured_speech(plan: Any) -> list[dict[str, float]] | None:
    """The speech regions measured in the audiobook itself (kept in ``plan["output"]``), or None
    when its files cannot be decoded or music runs under the whole reading: the transcript's word
    times are used then."""
    from .audio_activity import book_loudness, has_pauses, merge_activity_regions, speech_regions
    from .fsutil import atomic_write_json

    if not isinstance(plan, dict) or not plan.get("files"):
        return None
    output = Path(str(plan["output"]))
    try:
        kept = json.loads(output.read_text(encoding="utf-8"))
        if kept.get("schema") == ACTIVITY_SCHEMA:
            return merge_activity_regions(kept["regions"], bridge_seconds=0.0) or None
    except (OSError, ValueError, AttributeError, KeyError):
        pass
    try:
        levels = book_loudness(plan["files"], str(plan["ffmpeg"]))
    except (OSError, ValueError, KeyError):
        return None
    if levels is None:
        return None
    regions = speech_regions(levels)
    if not has_pauses(regions):
        regions = []
    output.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(output, {"schema": ACTIVITY_SCHEMA, "regions": regions}, separators=(",", ":"))
    return regions or None


def main(argv: list[str] | None = None) -> int:
    from .process_priority import lower_if_requested

    lower_if_requested()
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print("usage: reading_audio_alignment_worker REQUEST.json RESULT.json", file=sys.stderr)
        return 2
    request_path, result_path = Path(args[0]), Path(args[1])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    from . import reading_audio_alignment as alignment_module
    from .fsutil import atomic_write_json

    anchor_cache = Path(str(request.get("anchor_cache") or "")) if request.get("anchor_cache") else None
    if anchor_cache is not None and anchor_cache.is_file():
        try:
            alignment_module.load_anchor_cache_rows(json.loads(anchor_cache.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    try:
        measured = measured_speech(request.get("activity"))
        result = alignment_module.align_light_novel_to_transcript(
            request["chapters"],
            request["segments"],
            duration=float(request.get("duration") or 0.0),
            model=str(request.get("model") or ""),
            speech_regions=measured or request.get("speech_regions"),
            chapter_start_segments=_int_keys(request.get("chapter_start_segments")),
            chapter_start_reading_hints=_int_keys(request.get("chapter_start_reading_hints")),
            minimum_anchor_density=float(request.get("minimum_anchor_density") or 0.0),
            exact_regions=bool(measured),
        )
        result["timing_source"] = "audio" if measured else "stt"
        payload: dict[str, Any] = {"ok": True, "alignment": result}
    except Exception as exc:  # noqa: BLE001 - reported to the parent, which shows it on the job
        payload = {"ok": False, "error": str(exc), "type": type(exc).__name__}
    if anchor_cache is not None:
        try:
            atomic_write_json(anchor_cache, alignment_module.anchor_cache_rows())
        except OSError:
            pass
    atomic_write_json(result_path, payload, ensure_ascii=False, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
