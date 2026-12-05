"""Review round 8 (caches and speech check): what was kept for good and what was given up.

* The final-step corrections (onset lead, clock blocks, Japanese speech lines) got a new
  file each time an episode was prepared again and were never evicted or purged with the
  episode: the cache grew without limit.
* An ffprobe that did not answer (a busy or sleeping disk, a timeout) while choosing the
  Japanese audio track was reported as "no Japanese audio", a final answer: the speech
  check was never tried again and the episode was given up on.
Invented data only.
"""

from __future__ import annotations

from pathlib import Path


def test_final_step_corrections_are_evicted_like_other_repairs() -> None:
    from pudge.cache_management import DERIVED_CACHE_POLICIES, DERIVED_EPISODE_FOLDERS

    folders = {policy.folder for policy in DERIVED_CACHE_POLICIES.values()}
    for name in ("onset-lead", "clock-blocks", "speech-japanese-lines"):
        assert name in folders and name in DERIVED_EPISODE_FOLDERS, name


def test_an_audio_probe_that_did_not_answer_is_retried(tmp_path: Path, monkeypatch) -> None:
    from pudge.subtitles import stt
    from pudge.subtitles.verification import verification_failure

    video = tmp_path / "ep.mkv"
    video.write_bytes(b"video" * 100)
    answers = {
        "ffprobe_failed": "audio_probe_failed",
        "ffprobe_invalid_json": "audio_probe_failed",
        "no_audio_streams": "japanese_audio_stream_unavailable",
        "ambiguous_multiple_audio_streams": "japanese_audio_stream_unavailable",
    }
    for selection, reason in answers.items():
        monkeypatch.setattr(
            stt, "_select_japanese_audio_stream", lambda *_a, s=selection: (None, {"selection_reason": s})
        )
        path, details = stt.prepare_japanese_stt_reference(
            video,
            tmp_path / "cache",
            ffmpeg_path="ffmpeg",
            ffprobe_path="ffprobe",
            model="m",
            timeout_seconds=5,
        )
        assert path is None and details["reason"] == reason, selection
        failure = verification_failure({"stt": details})
        assert failure["retryable"] is (reason == "audio_probe_failed")
