"""A single subtitle file is timed the same way as one of several (one alignment, not two).

The path for one file missed what the other had learned, three times it had to be carried over by
hand; and the quality number of a prepared file depended on the path: files aligned alone got up to
25 points for their name and Jimaku entry, files chosen among several none. A right new file
(63 points) never replaced an old one with minutes of lines off (85). Invented data only.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import pudge.cli as cli
import pudge.syncing as syncing
from pudge.config import AppConfig, SyncConfig
from pudge.models import SubtitleCandidate
from pudge.subtitle_formats import write_srt
from pudge.subtitles.selection import upgrade_is_better
from pudge.subtitles.validation import quality_from_result

DETAILS = {
    "episode_match": "exact",
    "title_similarity": 100.0,
    "entry_anilist_match": True,
    "entry_anilist_id": 7,
    "requested_anilist_id": 7,
    "entry_exact_title_match": True,
    "language_purity": "japanese_only",
}


def _candidate(tmp_path: Path, name: str, **details) -> SubtitleCandidate:
    path = tmp_path / name
    if path.suffix == ".srt":
        write_srt([(10.0 + 5 * i, 12.0 + 5 * i, f"せりふ{name}{i}") for i in range(200)], path)
    else:
        path.write_bytes(b"PG")
    return SubtitleCandidate(
        path=path,
        source="jimaku",
        score=95.0,
        name=name,
        episode=1,
        verified_japanese=True,
        details={**DETAILS, **details},
    )


def _app(tmp_path: Path, monkeypatch, found: list[SubtitleCandidate]) -> tuple[AppConfig, Path]:
    config = AppConfig()
    config.config_path = tmp_path / "config.toml"
    config.library.database_path = tmp_path / "library.sqlite3"
    config.paths.cache_dir = tmp_path / "cache"
    config.paths.subtitle_dirs = []
    config.anilist.enabled = False
    config.matching.local_min_score = 0
    config.matching.ocr_image_subtitles = False
    video = tmp_path / "Show - 01.mkv"
    video.write_bytes(b"video")
    monkeypatch.setattr(cli, "find_embedded_japanese_subtitles", lambda *a, **k: [])
    monkeypatch.setattr(cli, "find_local_subtitles", lambda **k: list(found))
    return config, video


def _prepare(video: Path, config: AppConfig, *arguments: str) -> int:
    args = cli.build_parser().parse_args(["--prepare-only", "--offline", *arguments, str(video)])
    return cli.process_video(video, args, config, None)


@pytest.mark.parametrize("evaluate_all", [True, False])
def test_every_text_file_goes_through_one_alignment(tmp_path, monkeypatch, capsys, evaluate_all) -> None:
    only = _candidate(tmp_path, "ep.ja.srt")
    config, video = _app(tmp_path, monkeypatch, [only])
    config.matching.evaluate_all_jimaku = evaluate_all
    asked: list[list[tuple[str, str]]] = []

    def align(_video, candidates, *_a, **_k):
        asked.append([(candidate.source, candidate.name) for candidate in candidates])
        return candidates[0], candidates[0].path, {"sync_was_successful": True, "reason": "applied"}

    monkeypatch.setattr(cli, "optimize_candidates", align)
    monkeypatch.setattr(cli, "optimize_subtitle", lambda *a, **k: pytest.fail("the path of image subtitles"))
    assert _prepare(video, config) == 0
    # A file chosen by hand too.
    assert _prepare(video, config, "--sub", str(only.path)) == 0
    assert asked == [[("jimaku", "ep.ja.srt")], [("manual", "ep.ja.srt")]]
    assert capsys.readouterr().out.count("PREPARE_STATUS=ready") == 2


def test_an_image_subtitle_keeps_its_own_path(tmp_path, monkeypatch, capsys) -> None:
    config, video = _app(tmp_path, monkeypatch, [_candidate(tmp_path, "ep.ja.sup")])
    seen: list[str] = []
    monkeypatch.setattr(cli, "optimize_candidates", lambda *a, **k: pytest.fail("text only"))
    monkeypatch.setattr(
        cli,
        "optimize_subtitle",
        lambda _video, subtitle, *a, **k: seen.append(subtitle.name) or (subtitle, {"reason": "x"}),
    )
    assert _prepare(video, config) == 4
    assert seen == ["ep.ja.sup"] and "PREPARE_STATUS=waiting_text_subtitles" in capsys.readouterr().out


def test_a_single_file_of_another_episode_is_not_offered_raw(tmp_path, monkeypatch, capsys) -> None:
    """The raw file was offered before anything was known about it."""
    only = _candidate(tmp_path, "ep.ja.srt")
    config, video = _app(tmp_path, monkeypatch, [only])
    result = {
        "candidate_quality_accepted": False,
        "quality_fallback_attempts": [
            {"path": str(only.path), "reason": "another episode", "raw_fallback_disqualified": True}
        ],
    }
    monkeypatch.setattr(cli, "optimize_candidates", lambda *a, **k: (None, None, dict(result)))
    assert _prepare(video, config) == 4
    out = capsys.readouterr().out
    assert "PREPARED_RAW_SUBTITLE" not in out and "PREPARE_STATUS=waiting_subtitles" in out
    assert "another episode" in out  # its own reason, not "all candidates were rejected"

    result["quality_fallback_attempts"][0]["raw_fallback_disqualified"] = False
    assert _prepare(video, config, "--force-search") == 4
    assert f"PREPARED_RAW_SUBTITLE={only.path}" in capsys.readouterr().out


def _engines(monkeypatch, tmp_path: Path) -> list[str]:
    """No embedded track; the audio check and the full alignment take every file as it is."""
    steps: list[str] = []
    monkeypatch.setattr(syncing, "extract_embedded_timing_reference", lambda *a, **k: (None, {}))
    monkeypatch.setattr(
        syncing, "prepare_speech_reference", lambda *a, **k: steps.append("speech") or (None, {})
    )
    monkeypatch.setattr(
        syncing,
        "synchronize_subtitle",
        lambda _video, subtitle, *a, **k: (
            steps.append("check") or (subtitle, {"sync_was_successful": True, "alignment_score": 1.0})
        ),
    )
    monkeypatch.setattr(
        syncing,
        "_optimize_subtitle_unguarded",
        lambda _video, subtitle, *a, **k: (
            steps.append("align")
            or (subtitle, {"sync_was_successful": True, "reason": "applied", "engine": "alass"})
        ),
    )
    monkeypatch.setattr(syncing, "_apply_onset_lead", lambda _video, path, *a, **k: path)
    monkeypatch.setattr(syncing, "_second_candidate_check", lambda _v, c, p, r, *a, **k: (c, p, r))
    return steps


def test_the_audio_is_only_asked_to_choose_between_several(tmp_path, monkeypatch) -> None:
    steps = _engines(monkeypatch, tmp_path)
    one, two = _candidate(tmp_path, "a.srt"), _candidate(tmp_path, "b.srt")
    chosen, path, result = syncing.optimize_candidates(tmp_path / "v.mkv", [one], tmp_path, SyncConfig())
    assert chosen is one and path == one.path and steps == ["align"]
    assert result["candidate_context"]["entry_anilist_match"] is True
    steps.clear()
    assert syncing.optimize_candidates(tmp_path / "v.mkv", [one, two], tmp_path, SyncConfig())[0]
    assert steps == ["speech", "check", "check", "align"]


def test_a_file_timed_to_the_video_track_has_its_context_too(tmp_path, monkeypatch) -> None:
    """The first step of the choice returned a result without it: 0 points for the identity."""
    _engines(monkeypatch, tmp_path)
    one = _candidate(tmp_path, "a.srt")
    monkeypatch.setattr(
        syncing, "extract_embedded_timing_reference", lambda *a, **k: (one.path, {"language": "en"})
    )
    monkeypatch.setattr(
        syncing,
        "align_subtitle_timelines",
        lambda source, *a, **k: (
            source,
            {"sync_was_successful": True, "timeline_alignment_reliable": True, "offset_seconds": 0.0},
        ),
    )
    chosen, _path, result = syncing.optimize_candidates(tmp_path / "v.mkv", [one], tmp_path, SyncConfig())
    assert chosen is one and result["selection_reason"] == "subtitle_timeline_alignment"
    quality = quality_from_result(result, accepted=True, reason="ok")
    assert result["candidate_context"]["episode_match"] == "exact" and quality.identity_score == 25.0


@pytest.mark.parametrize("several", [False, True])
@pytest.mark.parametrize("speech_wins", [True, False])
def test_a_confirmed_map_on_two_clocks_is_heard_in_the_speech(
    tmp_path, monkeypatch, several, speech_wins
) -> None:
    """The way for several files trusted the exact entry of a file whose map put a stretch of lines
    seconds off; only the older way for one file asked the Japanese speech about such a map."""
    _engines(monkeypatch, tmp_path)
    found = [_candidate(tmp_path, "a.srt"), _candidate(tmp_path, "b.srt")][: 1 + several]
    cues = [(10.0 + 5 * i, 12.0 + 5 * i, f"line {i}") for i in range(200)]
    track, stairs, heard = (tmp_path / name for name in ("track.srt", "stairs.srt", "heard.srt"))
    for path in (track, heard):
        write_srt(cues, path)
    write_srt([(a - 4.5 * (i < 70), b - 4.5 * (i < 70), t) for i, (a, b, t) in enumerate(cues)], stairs)
    monkeypatch.setattr(
        syncing, "extract_embedded_timing_reference", lambda *a, **k: (track, {"language": "eng"})
    )
    monkeypatch.setattr(
        syncing,
        "align_subtitle_timelines",
        lambda source, *a, **k: (source, {"sync_was_successful": False, "reason": "no_timeline"}),
    )
    monkeypatch.setattr(
        syncing,
        "synchronize_with_alass",
        lambda *a, **k: (
            stairs,
            {
                "sync_was_successful": True,
                "engine": "alass",
                "offset_seconds": 0.0,
                "alass_blocks": 2,
                "alass_distinct_shifts": 2,
                "alass_shift_spread_seconds": 4.5,
            },
        ),
    )
    monkeypatch.setattr(
        syncing,
        "_exact_jimaku_timing_consensus",
        lambda items, **k: (items[0], {"accepted": True, "reason": "exact_jimaku_strong_clock"}),
    )
    repaired = tmp_path / "repaired.srt"
    repaired.write_bytes(stairs.read_bytes())
    monkeypatch.setattr(
        syncing, "repair_with_embedded_reference_piecewise", lambda *a, **k: (repaired, {"applied": True})
    )
    asked: list[tuple[str, Path]] = []

    def check(_video, subtitle, aligned, reference, *a, **k):
        asked.append((subtitle.name, aligned))
        assert reference == track
        if not speech_wins:
            return None, {"attempted": True, "decision": "alass"}
        speech = {
            "sync_was_successful": True,
            "reference_alignment_reliable": True,
            "engine": "japanese-stt+text-clock-plateaus",
        }
        return heard, {"attempted": True, "decision": "speech", "result": speech}

    monkeypatch.setattr(syncing, "_check_staircase_map_with_speech", check)
    chosen, path, result = syncing.optimize_candidates(
        tmp_path / "v.mkv", found, tmp_path, SyncConfig(), prefer_srt=False
    )
    assert chosen is found[0] and asked == [("a.srt", repaired)]  # one map is heard, as it would play
    decision = {"attempted": True, "decision": "speech" if speech_wins else "alass"}
    assert result["staircase_speech_check"] == decision  # on record: the rebuild rule leaves it alone
    if speech_wins:
        assert path == heard and result["selection_reason"] == "staircase_map_japanese_speech"
        assert result["engine"].startswith("japanese-stt") and result["reference_activity"]["available"]
    else:
        assert (
            result["selection_reason"] == "exact_jimaku_strong_clock" and "trusted-clock" in result["engine"]
        )


def test_the_name_of_a_file_does_not_keep_a_worse_timing() -> None:
    old = {"accepted": True, "confidence": "B", "score": 85.0, "identity_score": 25.0}
    new = {"accepted": True, "confidence": "B", "score": 86.0, "identity_score": 0.0}
    assert upgrade_is_better(old, new, minimum_gain=25.0)[0] is True  # 60 -> 86 without the names
    assert upgrade_is_better({**old, "identity_score": 0.0}, new, minimum_gain=25.0)[0] is False
    # The same file, checked again after its result learned the identity: no upgrade.
    same = {**new, "score": 111.0, "identity_score": 25.0}
    assert upgrade_is_better(new, same, minimum_gain=25.0)[0] is False
