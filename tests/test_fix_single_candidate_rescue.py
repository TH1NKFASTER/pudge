"""One Jimaku file aligned alone gets the same last-resort Japanese speech clock as a file
next to other candidates (``optimize_candidates``).  Invented data only."""

from __future__ import annotations

from pathlib import Path

import pudge.syncing as syncing
from pudge.config import SyncConfig
from pudge.models import SubtitleCandidate
from pudge.subtitle_formats import write_srt

_REJECTED = {
    "sync_was_successful": True,
    "reason": "applied",
    "engine": "alass+ffsubsync",
    "alignment_output_rejected": True,
    "alignment_output_guard": {"status": "rejected", "reason": "too_many_large_jumps"},
}


def _files(tmp_path: Path) -> tuple[Path, SubtitleCandidate, Path]:
    video = tmp_path / "capture.ts"
    video.write_bytes(b"video")
    subtitle = tmp_path / "ep.ja.srt"
    write_srt([(10.0 + 5 * i, 13.0 + 5 * i, f"せりふ{i}") for i in range(60)], subtitle)
    rescued = tmp_path / "speech.srt"
    write_srt([(140.0 + 5 * i, 143.0 + 5 * i, f"せりふ{i}") for i in range(60)], rescued)
    candidate = SubtitleCandidate(
        path=subtitle,
        source="jimaku",
        score=100.0,
        name=subtitle.name,
        details={"language_purity": "japanese_only", "episode_match": "exact"},
    )
    return video, candidate, rescued


def _fake_speech(rescued: Path, tried: list[Path]):
    def fake(_video, subtitle, *_a, **_k):
        tried.append(subtitle)
        return rescued, {
            "sync_was_successful": True,
            "reason": "applied",
            "engine": "japanese-stt+text-clock-plateaus",
            "reference_alignment_reliable": True,
        }

    return fake


def _rejecting_engines(monkeypatch) -> None:
    """Every audio engine makes a map that the output guard throws away."""
    monkeypatch.setattr(syncing, "extract_embedded_timing_reference", lambda *a, **k: (None, {}))
    monkeypatch.setattr(
        syncing, "_optimize_subtitle_unguarded", lambda _v, subtitle, *a, **k: (subtitle, dict(_REJECTED))
    )
    monkeypatch.setattr(syncing, "_guard_alignment_result", lambda *a, **k: None)
    monkeypatch.setattr(
        syncing, "_recover_rejected_clock", lambda _v, _s, path, result, *a, **k: (path, result)
    )
    monkeypatch.setattr(
        syncing, "subtitle_quality_accepted", lambda r: (not r.get("alignment_output_rejected"), "x")
    )


def test_rejected_single_file_gets_the_last_resort_speech_clock(tmp_path: Path, monkeypatch):
    video, candidate, rescued = _files(tmp_path)
    tried: list[Path] = []
    lead_steps: list[Path] = []
    _rejecting_engines(monkeypatch)
    monkeypatch.setattr(syncing, "_try_japanese_stt_fallback", _fake_speech(rescued, tried))

    def fake_lead(_video, path, result, *_a, **_k):
        lead_steps.append(path)
        result["onset_lead_correction"] = {"applied": False}
        return path

    monkeypatch.setattr(syncing, "_apply_onset_lead", fake_lead)

    chosen, path, result = syncing.optimize_candidates(video, [candidate], tmp_path / "cache", SyncConfig())
    assert chosen is candidate and path == rescued
    assert tried == [candidate.path] and lead_steps == [rescued]
    assert result["selection_reason"] == "last_resort_stt_after_all_candidates_failed"
    # What the quality score knows about the file is there, whichever step timed it.
    assert result["candidate_context"]["episode_match"] == "exact"

    # Not with the speech fallback off.
    tried.clear()
    off = SyncConfig(japanese_stt_fallback=False)
    assert syncing.optimize_candidates(video, [candidate], tmp_path / "cache", off)[:2] == (None, None)
    assert tried == []


def test_no_speech_clock_for_an_explicit_other_title(tmp_path: Path, monkeypatch):
    video, candidate, rescued = _files(tmp_path)
    candidate.details.update({"entry_anilist_id": 1, "requested_anilist_id": 2})
    tried: list[Path] = []
    _rejecting_engines(monkeypatch)
    monkeypatch.setattr(syncing, "_try_japanese_stt_fallback", _fake_speech(rescued, tried))
    outcome = syncing.optimize_candidates(video, [candidate], tmp_path / "cache", SyncConfig())
    assert outcome[:2] == (None, None) and outcome[2]["reason"] == "explicit_anilist_identity_mismatch"
    assert tried == []
