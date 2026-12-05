"""Review round 8 (alignment): small faults in what the pipeline measured and remembered.

* ALASS is given the cues in time order (write_srt sorts them). Its map was measured
  against the file in its own order, so one sign line moved to the end of the file made a
  constant +5 s map read as a 0.2 s median with an 8 s spread (not a constant shift).
* One failed ffprobe of a dual-audio file was remembered as "no Japanese track" for the
  rest of the run: the dubbed default track was used for timing.
* Copies of one translation (SRT+ASS, re-uploads) counted as independent releases in the
  "three releases agree on the audio clock" shortcut, which skips every later check.
Invented data only.
"""

from __future__ import annotations

from pathlib import Path

from pudge import syncing
from pudge.subtitle_formats import write_srt


def _cues(count: int = 60) -> list[tuple[float, float, str]]:
    return [(10.0 + 3.0 * i, 11.5 + 3.0 * i, f"台詞{i}") for i in range(count)]


def test_the_map_is_measured_in_the_order_alass_was_given(tmp_path: Path) -> None:
    cues = _cues()
    moved = cues[:20] + cues[21:] + [cues[20]]  # a line moved to the end of the file
    source = tmp_path / "source.srt"
    write_srt(moved, source, preserve_order=True)
    aligned = tmp_path / "aligned.srt"
    write_srt([(s + 5.0, e + 5.0, t) for s, e, t in cues], aligned)  # ALASS output: time order
    summary = syncing._subtitle_shift_summary(source, aligned)
    assert summary["offset_seconds"] == 5.0
    assert summary["alass_constant_shift"] is True


def test_a_failed_audio_probe_is_asked_again(tmp_path: Path, monkeypatch) -> None:
    from pudge.subtitles import stt

    video = tmp_path / "dual.mkv"
    video.write_bytes(b"video")
    answers = [
        (None, {"available": False, "selection_reason": "ffprobe_failed"}),
        (
            1,
            {
                "available": True,
                "audio_position": 1,
                "stream_count": 2,
                "selection_reason": "japanese_language_tag",
            },
        ),
    ]
    calls: list[Path] = []

    def probe(path, _ffprobe):
        calls.append(path)
        return answers.pop(0)

    monkeypatch.setattr(stt, "_select_japanese_audio_stream", probe)
    syncing._JAPANESE_AUDIO_SPEC_CACHE.clear()
    assert syncing._japanese_audio_stream_spec(video, "ffmpeg") is None
    assert syncing._japanese_audio_stream_spec(video, "ffmpeg") == "0:a:1"
    assert syncing._japanese_audio_stream_spec(video, "ffmpeg") == "0:a:1"  # remembered now
    assert len(calls) == 2


def _consensus_items(tmp_path: Path, files: dict[str, tuple[str, float]], reused: tuple[str, ...] = ()):
    from pudge.models import SubtitleCandidate

    items = []
    for name, (text, offset) in files.items():
        path = tmp_path / name
        write_srt([(1.0 + i, 2.0 + i, f"{text}{i}") for i in range(20)], path)
        candidate = SubtitleCandidate(
            path, "jimaku", 90.0, name, details={"episode_match": "exact", "entry_anilist_match": True}
        )
        result = {"sync_was_successful": True, "offset_seconds": offset}
        if name in reused:
            result["alignment_reused_from"] = "other.srt"
        items.append((candidate, path, result))
    return items


def test_copies_of_one_translation_are_one_voice_in_the_audio_clock_consensus(tmp_path: Path) -> None:
    copies = _consensus_items(
        tmp_path,
        {"A.ja.srt": ("台詞", 0.01), "A (re-upload).ja.srt": ("台詞", 0.02), "B.ja.srt": ("別訳", 0.03)},
    )
    selected, payload = syncing._exact_jimaku_audio_clock_consensus(copies, cache_dir=tmp_path / "cache")
    assert selected is None and payload["independent_candidates"] == 2
    three = copies + _consensus_items(tmp_path, {"C.ja.srt": ("第三訳", 0.0)})
    selected, payload = syncing._exact_jimaku_audio_clock_consensus(three, cache_dir=tmp_path / "cache")
    assert selected is not None and payload["independent_candidates"] == 3
    reused = _consensus_items(
        tmp_path,
        {"D.ja.srt": ("一", 0.0), "E.ja.srt": ("二", 0.0), "F.ja.srt": ("三", 0.0)},
        reused=("F.ja.srt",),
    )
    assert syncing._exact_jimaku_audio_clock_consensus(reused, cache_dir=tmp_path / "cache")[0] is None
