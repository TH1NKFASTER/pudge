"""Prepared episodes are prepared again when the steps after the alignment change.

cold-open-3 (pudge-nov27a) did not reach Black Clover 2nd Season E8: Watch played the
subtitles prepared before it ("play.fast ... reason=cached"); only Debug -> "Delete the
current ones and choose again" made the new step run. The final-pipeline manifest records
the versions of those steps (clock blocks, scale check, cold open, onset lead, candidate
choice); a Ready episode prepared by other versions is now prepared again in the
background, once per change, keeping its subtitles playable meanwhile. Watched episodes and
manual choices are left alone. Invented data only.
"""

from __future__ import annotations

import json

from pudge import pipeline_cache, subtitle_migrations
from subtitle_rebuild_support import assert_not_prepared_again, assert_rebuilding_with_subtitles_kept
from t71g08_support import subtitle_library


def _prepared_by(manager, video, steps: str | None) -> None:
    row = manager.db.episode_by_path(video)
    manifest = pipeline_cache.save_final_pipeline_result(
        video, manager.config, subtitle=row.subtitle_path, subtitle_id=None, source="jimaku"
    )
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    if steps is None:
        payload.pop("pipeline_steps", None)  # written before the versions were recorded
    else:
        payload["pipeline_steps"] = steps
    manifest.write_text(json.dumps(payload), encoding="utf-8")


def test_an_episode_prepared_by_older_final_steps_is_prepared_again_once(tmp_path, monkeypatch) -> None:
    manager, video, _commands = subtitle_library(tmp_path, monkeypatch)
    _prepared_by(manager, video, "clock-blocks-1|scale-1|cold-open-2|onset-lead-2|choice-1")
    assert subtitle_migrations.run_rule(manager, "final_steps") == 1
    assert_rebuilding_with_subtitles_kept(manager, video)
    assert subtitle_migrations.run_rule(manager, "final_steps") == 0  # once per change
    rule = subtitle_migrations.RULES_BY_ID["final_steps"]
    assert manager.db.get_state(rule.progress_key, "") == "steps:" + pipeline_cache.pipeline_steps_version()


def test_the_rule_runs_again_after_the_next_change(tmp_path, monkeypatch) -> None:
    manager, video, _commands = subtitle_library(tmp_path, monkeypatch)
    _prepared_by(manager, video, pipeline_cache.pipeline_steps_version())
    assert subtitle_migrations.run_rule(manager, "final_steps") == 0  # current: nothing to do
    assert_not_prepared_again(manager, video)
    monkeypatch.setattr(pipeline_cache, "pipeline_steps_version", lambda: "a|b|cold-open-4|d|e")
    assert subtitle_migrations.run_rule(manager, "final_steps") == 1  # the next release's change
    assert_rebuilding_with_subtitles_kept(manager, video)


def test_watched_manual_and_unrecorded_selections_are_left_alone(tmp_path, monkeypatch) -> None:
    manager, video, _commands = subtitle_library(tmp_path, monkeypatch)
    _prepared_by(manager, video, "old|old|old|old|old")
    row = manager.db.episode_by_path(video)
    row.state = "watched"
    manager.db.upsert_episode(row)
    assert subtitle_migrations.run_rule(manager, "final_steps") == 0
    assert_not_prepared_again(manager, video)

    (tmp_path / "manual").mkdir()
    manager, video, _commands = subtitle_library(tmp_path / "manual", monkeypatch)
    _prepared_by(manager, video, "old|old|old|old|old")
    row = manager.db.episode_by_path(video)
    manager.db.record_subtitle_history(
        video_path=video,
        media_id=row.media_id,
        episode=row.episode,
        source="manual",
        candidate_name="mine.srt",
        candidate_path=row.subtitle_path,
        status="selected",
        details={},
    )
    assert subtitle_migrations.run_rule(manager, "final_steps") == 0
    assert_not_prepared_again(manager, video)

    # A manifest written before the versions were recorded counts as current (as on load).
    (tmp_path / "legacy").mkdir()
    manager, video, _commands = subtitle_library(tmp_path / "legacy", monkeypatch)
    _prepared_by(manager, video, None)
    assert subtitle_migrations.run_rule(manager, "final_steps") == 0
    assert_not_prepared_again(manager, video)
