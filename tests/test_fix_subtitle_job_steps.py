"""The subtitle queue in steps (audit of the code's structure, December 2026).

``AnimeManager.process_subtitle_jobs`` was one function of 1500 lines: claiming the jobs, asking
for the worker, running it and every outcome. It claims and loops now; a job is ``SubtitleJob``
(pudge/subtitle_job.py), its worker pudge/prepare_worker.py, the retry rules
pudge/subtitle_retry.py. The behaviour of whole runs is covered by the tests of the queue
(test_fix_subtitle_job_retries and others); here are the parts between them.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from pudge.manager_models import LibraryAnime, LibraryEpisode
from pudge.subtitle_job import (
    READY,
    JobOutcome,
    PreparedSubtitles,
    SubtitleJob,
    UpgradeRequest,
    media_arguments,
    wait_detail,
)
from pudge.subtitle_retry import RETRY_EXHAUSTED
from test_web_app import make_api


def test_the_result_the_worker_printed_is_read_line_by_line() -> None:
    meta = {
        "source": "jimaku",
        "name": "Show - 05.srt",
        "candidate_path": "/cache/Show - 05.srt",
        "score": 91.5,
    }
    printed = PreparedSubtitles.printed(
        "\n".join(
            [
                "a line of a library without a sign",
                "PREPARE_STATUS=ready",
                "PREPARED_SUBTITLE=/cache/prepared/a=b.srt ",
                "PREPARED_RAW_SUBTITLE=",
                "PREPARED_EMBEDDED_SID=",
                "PREPARED_PART_BOUNDARY=712.5",
                "SUBTITLE_CANDIDATE_FINGERPRINT=abc123",
                "PREPARED_SUBTITLE_META=" + json.dumps(meta),
            ]
        )
    )
    assert printed.status == "ready"
    assert printed.subtitle == Path("/cache/prepared/a=b.srt")
    assert printed.raw_unsynced is None and printed.embedded_sid is None
    assert printed.part_boundary == 712.5
    assert printed.candidate_fingerprint == "abc123"
    assert printed.meta == meta
    assert printed.origin == "jimaku"
    assert printed.name("-") == "Show - 05.srt"
    assert printed.source_path == "/cache/Show - 05.srt"
    assert not printed.is_image


def test_a_damaged_result_line_is_no_result_not_an_error() -> None:
    printed = PreparedSubtitles.printed(
        "PREPARED_PART_BOUNDARY=soon\nPREPARED_SUBTITLE_META={broken\nPREPARE_STATUS=no_match\n"
    )
    assert printed.part_boundary is None
    assert printed.meta == {}
    assert printed.status == "no_match"
    assert PreparedSubtitles.printed("PREPARED_SUBTITLE_META=[1, 2]").meta == {}


@pytest.mark.parametrize(
    ("lines", "origin", "image"),
    [
        ("PREPARED_EMBEDDED_SID=3", "embedded", False),
        ("PREPARED_SUBTITLE=/c/x.srt", "external", False),
        ("PREPARED_SUBTITLE=/c/x.sup", "external", True),
        (
            'PREPARED_SUBTITLE=/c/x.srt\nPREPARED_SUBTITLE_META={"generated_by_ocr": true, "source": "jimaku"}',
            "ocr",
            False,
        ),
    ],
)
def test_where_the_prepared_subtitles_come_from(lines: str, origin: str, image: bool) -> None:
    printed = PreparedSubtitles.printed(lines)
    assert (printed.origin, printed.is_image) == (origin, image)


def test_the_present_subtitles_come_back_from_their_copy(tmp_path: Path) -> None:
    present, copy = tmp_path / "library" / "a.srt", tmp_path / "copy.srt"
    copy.write_text("old", encoding="utf-8")
    request = UpgradeRequest(
        {"previous_subtitle_path": str(present), "previous_embedded_sid": None}, backup=copy
    )
    request.restore_file()  # also when the folder went meanwhile
    assert present.read_text(encoding="utf-8") == "old"
    request.drop_backup()
    assert not copy.exists() and present.exists()
    request.drop_backup()


@pytest.mark.parametrize(
    ("values", "automatic"),
    [
        ({}, True),
        ({"fresh_rebuild": True}, False),
        ({"forced": True}, False),
        ({"manual_retry": True}, False),
    ],
)
def test_only_the_daily_check_skips_files_it_compared_before(values: dict, automatic: bool) -> None:
    assert UpgradeRequest(values).automatic_check is automatic


def test_a_title_is_named_with_its_length_and_format_when_known() -> None:
    known = LibraryAnime(
        media_id=7, title="Show", status="CURRENT", episodes=12, format="TV", titles=["Show", "ショー"]
    )
    arguments = media_arguments(known)
    assert arguments[:4] == ["--media-id", "7", "--media-title", "Show"]
    assert json.loads(arguments[arguments.index("--media-titles-json") + 1]) == ["Show", "ショー"]
    assert arguments[-4:] == ["--media-episodes", "12", "--media-format", "TV"]
    assert "--media-episodes" not in media_arguments(LibraryAnime(media_id=7, title="Show", status="CURRENT"))


def _queue(api, tmp_path: Path, episodes: range) -> list[Path]:
    api.manager.db.upsert_anime(
        LibraryAnime(media_id=7, title="Show", status="CURRENT", episodes=12, progress=4)
    )
    videos = []
    for episode in episodes:
        video = (tmp_path / f"Show - {episode:02d}.mkv").resolve()
        video.write_bytes(b"video")
        api.manager.db.upsert_episode(
            LibraryEpisode(
                media_id=7, title="Show", episode=episode, video_path=video, state="waiting_subtitles"
            )
        )
        api.manager.db.queue_subtitle_job(video, 7, episode, priority=100 + episode)
        videos.append(video)
    return videos


def test_a_pass_that_ends_early_returns_the_jobs_it_did_not_reach(tmp_path: Path, monkeypatch) -> None:
    api = make_api(tmp_path)
    videos = _queue(api, tmp_path, range(5, 8))
    before = {row["video_path"]: dict(row) for row in api.manager.db.subtitle_jobs()}
    answers = iter([None])  # the pass may begin; at its first job a video plays
    monkeypatch.setattr(
        api.manager.work_scheduler, "background_wait_reason", lambda *_a, **_k: next(answers, "foreground")
    )
    monkeypatch.setattr(
        "pudge.prepare_worker.subprocess.Popen", lambda *_a, **_k: pytest.fail("a worker started meanwhile")
    )

    assert api.manager.process_subtitle_jobs(limit=3) == 0

    after = {row["video_path"]: dict(row) for row in api.manager.db.subtitle_jobs()}
    for video in map(str, videos):
        assert after[video]["state"] == "pending"
        assert after[video]["attempts"] == before[video]["attempts"]
        assert after[video]["priority"] == before[video]["priority"]
        assert after[video]["last_error"] == wait_detail("foreground")


def test_a_step_that_raises_ends_that_job_only(tmp_path: Path, monkeypatch) -> None:
    """The jobs claimed with it go on; it tries again later, less often each time."""
    api = make_api(tmp_path)
    first, second = _queue(api, tmp_path, range(5, 7))
    monkeypatch.setattr(api.manager.work_scheduler, "background_wait_reason", lambda *_a, **_k: None)
    prepared: list[Path] = []

    def container(job: SubtitleJob) -> JobOutcome | None:
        if job.video == first:
            raise OSError(28, "No space left on device")
        prepared.append(job.video)
        return READY

    monkeypatch.setattr(SubtitleJob, "_unreadable_container", container)
    api.manager.db.queue_subtitle_job(first, 7, 5, priority=300)  # claimed first
    now = time.time()
    assert api.manager.process_subtitle_jobs(limit=2) == 1
    assert prepared == [second]
    row = next(row for row in api.manager.db.subtitle_jobs() if row["video_path"] == str(first))
    assert row["state"] == "pending" and int(row["attempts"]) == 1
    assert "No space left on device" in row["last_error"]
    delay = float(row["next_check"]) - now
    assert delay >= 60
    # Again and again: the waits grow, then it asks for the person.
    for _ in range(4):
        with api.manager.db.connect() as conn:
            conn.execute("UPDATE subtitle_jobs SET next_check=0 WHERE video_path=?", (str(first),))
        api.manager.process_subtitle_jobs(limit=1)
    row = next(row for row in api.manager.db.subtitle_jobs() if row["video_path"] == str(first))
    assert row["state"] == "needs_action" and row["action_code"] == RETRY_EXHAUSTED
