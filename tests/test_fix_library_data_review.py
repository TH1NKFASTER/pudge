"""Found in a real library's data and logs (review of December 2026).

* "NCOPa" / "NCOPb", the creditless openings of a BD batch, were episodes waiting for subtitles
  (searched, aligned and retried for months); Anitomy knows the bare word and its number only.
* 1246 interrupted speech-to-text jobs of deleted audiobooks were "ready to resume" at every launch.
* 13 GB of episode copies prepared for the iPhone stayed after their episodes were watched and
  deleted: only the copies' own 16 GB budget ever removed one.
* The background agent is a new process every few minutes: the hourly walk over the cache folders
  and the OP/ED pass (a Python worker) ran every time.
* The daily check of every Ready episode for better subtitles aligned the same files again: 95
  episodes, 10 to 70 seconds of CPU each, with the same score every day.
* The last episode of a season waited for its subtitles with one look a day: AniList marks the
  title finished on the day it airs, and a finished title was an archive.
* Every feed poll parsed the 6200 kept release names again (for a field nothing reads) and wrote
  the 6 MB of them back unchanged.
"""

from __future__ import annotations

import datetime
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest

from pudge import subtitle_migrations  # noqa: F401 - loaded before subprocess.Popen is patched
from pudge.cache_management import DERIVED_ENFORCED_AT_KEY, enforce_derived_caches
from pudge.cli import _subtitle_candidate_set_fingerprint, build_parser, process_video
from pudge.config import AppConfig
from pudge.database import Database
from pudge.job_center import INTERRUPTED_JOB_MAX_AGE_SECONDS, JobCenter
from pudge.manager import _subtitle_upgrade_backoff_hours
from pudge.manager_models import LibraryAnime, LibraryEpisode
from pudge.models import SubtitleCandidate
from pudge.release_parser import parse_release_name
from pudge.subtitle_retry import finished_episode_days, source_retry_delay_seconds

DAY = 86400.0


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("[Group] Show S2 - NCOPa [BD 1080p FLAC] [65699D2B].mkv", "NCOP"),
        ("[Group] Show - NCEDb.mkv", "NCED"),
        ("[Group] Show NCOPv2.mkv", "NCOP"),
        ("[Group] Show - NCED1a [BD].mkv", "NCED"),
        ("[Group] Show - S01NCOP1.mkv", "NCOP"),
        ("[Group] Show - NCOP1 [BD].mkv", "NCOP"),
    ],
)
def test_a_lettered_creditless_opening_is_an_extra(name: str, kind: str) -> None:
    parsed = parse_release_name(name)
    assert parsed.extra and parsed.episode is None and parsed.anime_type == kind


def test_an_episode_stays_an_episode() -> None:
    for name in ("[Group] Show - 05 [1080p].mkv", "Show.S01E05.mkv", "[Group] Synced - 05.mkv"):
        parsed = parse_release_name(name)
        assert not parsed.extra and parsed.episode == 5, name


def test_interrupted_jobs_of_the_past_are_forgotten(tmp_path) -> None:
    db = Database(tmp_path / "db.sqlite3")
    jobs = JobCenter(db)
    old = jobs.start("stt", "deleted long ago", resumable=True, correlation_id="audiobook-stt:1")
    first = jobs.start("ocr", "volume", resumable=True, correlation_id="manga-ocr:1")
    again = jobs.start("ocr", "volume", resumable=True, correlation_id="manga-ocr:1")
    alone = jobs.start("ocr", "no key", resumable=True)
    done = jobs.start("stt", "done", resumable=True, correlation_id="audiobook-stt:2")
    jobs.checkpoint(old, {"chunk": 3})
    jobs.finish(done)
    with db.connect() as conn:
        conn.execute(
            "UPDATE app_jobs SET created_at=? WHERE id IN (?,?)",
            (time.time() - INTERRUPTED_JOB_MAX_AGE_SECONDS - 60, old, done),
        )
        conn.execute("UPDATE app_jobs SET created_at=created_at-5 WHERE id=?", (first,))
    center = JobCenter(db)  # the next launch
    assert center.get(old) is None and center.get(first) is None
    assert center.get(again)["state"] == "queued" and center.get(alone)["state"] == "queued"
    assert center.get(done)["state"] == "succeeded"
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM app_job_checkpoints").fetchone()[0] == 0


def _iphone_copy(db: Database, root: Path, source: str, name: str, age_days: float) -> Path:
    path = root / "video" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")
    stamp = time.time() - age_days * DAY
    os.utime(path, (stamp, stamp))
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO iphone_prepared(source,size,mtime_ns,result) VALUES(?,1,1,?)",
            (source, json.dumps({"path": str(path), "sizeBytes": 5})),
        )
    return path


def test_phone_copies_go_a_few_days_after_their_episode(tmp_path) -> None:
    from pudge.iphone_service import IPhoneService

    db = Database(tmp_path / "db.sqlite3")
    root = tmp_path / "iphone"
    IPhoneService(db, root)  # its tables
    video = tmp_path / "Show - 01.mkv"
    video.write_bytes(b"x")
    db.upsert_episode(LibraryEpisode(media_id=1, title="Show", episode=1, video_path=video))
    with db.connect() as conn:
        here = int(conn.execute("SELECT id FROM episodes").fetchone()[0])
    kept = _iphone_copy(db, root, f"video:{here}", "here.mp4", 40)
    smaller = _iphone_copy(db, root, f"video:{here}:smaller", "here-smaller.mp4", 40)
    gone = _iphone_copy(db, root, f"video:{here + 1}", "gone.mp4", 4)
    gone_smaller = _iphone_copy(db, root, f"video:{here + 1}:saver", "gone-saver.mp4", 4)
    fresh = _iphone_copy(db, root, f"video:{here + 2}", "fresh.mp4", 1)  # a phone may still fetch it
    unknown = _iphone_copy(db, root, "covers:7", "replaced.mp4", 9)  # no episode's copy any more
    cues = root / "video" / "cues-abc.json"
    cues.write_text("{}")
    old_cues = root / "video" / "cues-old.json"
    old_cues.write_text("{}")
    os.utime(old_cues, (time.time() - 100 * DAY,) * 2)

    report = enforce_derived_caches(db, tmp_path / "cache", iphone_root=root, force=True)

    assert kept.exists() and smaller.exists() and fresh.exists() and cues.exists()
    assert not gone.exists() and not gone_smaller.exists() and not unknown.exists()
    assert not old_cues.exists()
    assert report["folders"]["iphone-video"]["removed"] == 3

    class Broken:
        def __getattr__(self, name):
            return getattr(db, name)

        def connect(self):
            raise sqlite3.OperationalError("database is locked")

    from pudge.cache_management import _iphone_videos_in_use

    assert _iphone_videos_in_use(Broken()) is None  # not known: nothing of the copies goes


def test_the_cache_walk_is_hourly_across_processes(tmp_path, monkeypatch) -> None:
    from pudge import cache_management

    db = Database(tmp_path / "db.sqlite3")
    cache = tmp_path / "cache"
    now = time.time()
    assert enforce_derived_caches(db, cache, now=now)["skipped"] is False
    # Another process: nothing in its memory, the library's note is there.
    monkeypatch.setattr(cache_management, "_derived_enforced_at", {})
    assert enforce_derived_caches(db, cache, now=now + 600) == {"skipped": True}
    assert enforce_derived_caches(db, cache, now=now + 600, force=True)["skipped"] is False
    monkeypatch.setattr(cache_management, "_derived_enforced_at", {})
    assert enforce_derived_caches(db, cache, now=now + 4300)["skipped"] is False
    # A clock set back does not hold it off.
    db.set_state(DERIVED_ENFORCED_AT_KEY, str(now + 10 * DAY))
    monkeypatch.setattr(cache_management, "_derived_enforced_at", {})
    assert enforce_derived_caches(db, cache, now=now + 5000)["skipped"] is False


def test_an_idle_op_ed_pass_rests_until_the_library_changes(tmp_path, monkeypatch) -> None:
    from tests.test_manager import _upgrade_manager

    manager = _upgrade_manager(tmp_path)
    passes: list[str] = []
    answer = {"status": "idle"}
    monkeypatch.setattr(
        manager, "_intro_detection_pass", lambda **_kwargs: passes.append("pass") or dict(answer)
    )
    assert manager.run_intro_detection() == 0 and len(passes) == 1
    assert manager.run_intro_detection() == 0 and len(passes) == 1
    # A new episode file: looked at again.
    video = tmp_path / "library" / "New - 01.mkv"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"x")
    manager.db.upsert_episode(LibraryEpisode(media_id=1, title="New", episode=1, video_path=video))
    assert manager.run_intro_detection() == 0 and len(passes) == 2
    manager.run_intro_detection()
    assert len(passes) == 2
    # After the rest (a result's retry may be due), and never after a pass that did something.
    note = json.loads(manager.db.get_state(manager.INTRO_IDLE_KEY))
    manager.db.set_state(manager.INTRO_IDLE_KEY, json.dumps({**note, "at": note["at"] - 3700}))
    answer.update(status="ran", analysed=2)
    assert manager.run_intro_detection() == 2 and len(passes) == 3
    assert manager.run_intro_detection() == 2 and len(passes) == 4


def _checked_library(tmp_path, monkeypatch, status: str = "FINISHED"):
    """A Ready episode whose worker answers ``Worker.stdout``; ``Worker.commands``: its calls."""
    from tests.test_fix_review_downloads import _FakePrepare, _manager

    manager = _manager(tmp_path)
    manager.config.jimaku.api_key = "key"
    manager.config.matching.auto_upgrade_subtitles = True
    manager.db.upsert_anime(LibraryAnime(media_id=1, title="Show", status="CURRENT", media_status=status))
    video = (tmp_path / "Show - 01.mkv").resolve()
    video.write_bytes(b"video")
    chosen = (tmp_path / "chosen.srt").resolve()
    chosen.write_text("1\n00:00:01,000 --> 00:00:02,000\nあ\n", encoding="utf-8")
    manager.db.upsert_episode(
        LibraryEpisode(
            media_id=1,
            title="Show",
            episode=1,
            video_path=video,
            subtitle_path=chosen,
            state="ready",
            subtitle_origin="jimaku",
        )
    )
    monkeypatch.setattr(manager, "_cached_embedded_subtitle_details", lambda *_a, **_k: ("", None, None))

    class Worker(_FakePrepare):
        instances = []
        returncode = 0
        stdout = (
            f"PREPARED_SUBTITLE={chosen}\nSUBTITLE_CANDIDATE_FINGERPRINT=files-1\n"
            'PREPARED_SUBTITLE_META={"source":"jimaku","quality":{"score":60.0}}\nPREPARE_STATUS=ready\n'
        )

    monkeypatch.setattr("pudge.prepare_worker.subprocess.Popen", Worker)

    def check(**kwargs) -> list[str]:
        manager.db.set_state(manager._subtitle_upgrade_checked_key(video), "0")
        assert manager.schedule_subtitle_upgrades(**kwargs) == 1
        manager.process_subtitle_jobs(limit=1)
        return [str(part) for part in Worker.instances[-1].command]

    return manager, video, chosen, Worker, check


def test_an_upgrade_check_never_aligns_the_same_files_twice(tmp_path, monkeypatch) -> None:
    manager, video, chosen, worker, check = _checked_library(tmp_path, monkeypatch)
    flag = "--evaluated-candidate-fingerprint"
    assert flag not in check()  # the first check compares them
    command = check()
    assert command[command.index(flag) + 1] == "files-1" and "--force-search" in command

    # The worker saw the same files: everything stays, and no "rejected" row a day.
    outcome_key = manager._subtitle_candidate_fingerprint_state_key(video) + ":outcome"
    outcome = manager.db.get_state(outcome_key, "")
    history = len(manager.db.subtitle_history())
    worker.returncode = 4
    worker.stdout = "SUBTITLE_CANDIDATE_FINGERPRINT=files-1\nPREPARE_STATUS=waiting_unchanged_candidates\n"
    assert flag in check()
    episode = manager.db.episode_by_path(video)
    assert episode.state == "ready" and episode.subtitle_path == chosen
    assert episode.subtitle_origin == "jimaku"
    assert manager.db.subtitle_jobs() == []
    assert manager.db.get_state(manager._subtitle_upgrade_state_key(video), "") == ""
    assert manager.db.get_state(outcome_key, "") == outcome != "terminal"
    assert len(manager.db.subtitle_history()) == history

    # Asked for by the person, another file, other settings: compared again.
    assert flag not in check(force=True)
    manager.config.sync.max_offset_seconds = 1234.0
    assert flag not in check()


def test_a_check_cut_short_is_no_verdict(tmp_path, monkeypatch) -> None:
    _manager, _video, _chosen, worker, check = _checked_library(tmp_path, monkeypatch)
    worker.stdout = "Jimaku API error: timeout\n" + worker.stdout
    check()
    assert "--evaluated-candidate-fingerprint" not in check()


def test_the_worker_skips_the_alignment_of_an_evaluated_set(tmp_path, monkeypatch, capsys) -> None:
    video = tmp_path / "Show - 09.mkv"
    video.write_bytes(b"video")
    candidates = []
    for name in ("one", "two"):
        path = tmp_path / f"{name}.srt"
        path.write_text(f"1\n00:00:01,000 --> 00:00:02,000\n字幕{name}\n", encoding="utf-8")
        candidates.append(
            SubtitleCandidate(
                path=path, source="jimaku", score=100.0, name=name, episode=9, verified_japanese=True
            )
        )
    config = AppConfig()
    config.config_path = tmp_path / "config.toml"
    config.library.database_path = tmp_path / "library.sqlite3"
    config.paths.cache_dir = tmp_path / "cache"
    config.paths.subtitle_dirs = []
    config.anilist.enabled = False
    config.matching.local_min_score = 0.0
    config.matching.evaluate_all_jimaku = True
    monkeypatch.setattr("pudge.cli.find_local_subtitles", lambda **_kwargs: list(candidates))

    class Aligned(Exception):
        pass

    def align(*_args, **_kwargs):
        raise Aligned

    monkeypatch.setattr("pudge.cli.optimize_candidates", align)
    known = _subtitle_candidate_set_fingerprint(candidates)

    def run(fingerprint: str, *more: str) -> int:
        command = ["--prepare-only", "--offline", "--force-search", "--evaluated-candidate-fingerprint"]
        return process_video(
            video, build_parser().parse_args([*command, fingerprint, *more, str(video)]), config, None
        )

    assert run(known) == 4
    assert "PREPARE_STATUS=waiting_unchanged_candidates" in capsys.readouterr().out
    for fingerprint, more in (("another", ()), ("", ()), (known, ("--resync",))):
        with pytest.raises(Aligned):
            run(fingerprint, *more)


def test_finished_titles_are_checked_less_often(tmp_path, monkeypatch) -> None:
    hours = [_subtitle_upgrade_backoff_hours(count, finished=True) for count in range(8)]
    assert hours == [6.0, 6.0, 12.0, 24.0, 48.0, 72.0, 72.0, 72.0]
    assert _subtitle_upgrade_backoff_hours(500, finished=True) == 72.0
    for status, due in (("RELEASING", 1), ("FINISHED", 0)):
        folder = tmp_path / status
        folder.mkdir()
        manager, video, *_rest = _checked_library(folder, monkeypatch, status)
        manager.db.set_state(manager._subtitle_upgrade_attempts_key(video), "9")
        manager.db.set_state(manager._subtitle_upgrade_checked_key(video), str(time.time() - 30 * 3600))
        manager._subtitle_engine_since(time.time() - 40 * 3600)  # checked by these versions already
        assert manager.schedule_subtitle_upgrades() == due


def test_a_feed_poll_without_news_reads_only(tmp_path, monkeypatch) -> None:
    from pudge.manager_models import NyaaRelease
    from pudge.providers import nyaa

    def release(number: int) -> NyaaRelease:
        return NyaaRelease(
            title=f"[Group] Show - {number:02d} (1080p)",
            link=f"https://feed.invalid/{number}",
            torrent_url="",
            info_hash=f"{number:040x}",
            size_text="",
            size_bytes=0,
            seeders=0,
            leechers=0,
            downloads=0,
            trusted=True,
            remake=False,
        )

    def parsed(_title: str) -> int:
        raise AssertionError("a release name was parsed")

    monkeypatch.setattr(nyaa, "release_episode", parsed)
    path = tmp_path / "feeds" / "feed.json"
    kept = nyaa._merge_release_history(path, [release(2), release(1)], source="feed")
    assert nyaa._load_release_history(path) == kept
    os.utime(path, (1, 1))
    assert nyaa._merge_release_history(path, [release(2)], source="feed") == kept
    assert path.stat().st_mtime == 1
    assert nyaa._merge_release_history(path, [release(3), release(2)], source="feed") == [release(3), *kept]
    assert path.stat().st_mtime != 1 and len(nyaa._load_release_history(path)) == 3


def _days_ago(days: int) -> str:
    return (datetime.date.today() - datetime.timedelta(days=days)).isoformat()


@pytest.mark.parametrize(
    ("status", "days", "seconds"),
    [
        ("FINISHED", 0, 600),
        ("FINISHED", 5, 3600),
        ("FINISHED", 30, 6 * 3600),
        ("FINISHED", 300, 24 * 3600),
        ("FINISHED", None, 24 * 3600),
        ("RELEASING", 0.5, 600),
        ("RELEASING", 4.0, 3600),
        ("RELEASING", 40.0, 6 * 3600),
        ("RELEASING", None, 600),
        (None, None, 600),
    ],
)
def test_new_episodes_are_looked_for_often_and_archives_rarely(status, days, seconds) -> None:
    delay = source_retry_delay_seconds(poll_minutes=10, media_status=status, days=days)
    assert delay == seconds


def test_the_age_of_an_episode_of_a_finished_title() -> None:
    weekly = LibraryAnime(
        media_id=1, title="Weekly", episodes=12, start_date=_days_ago(78), end_date=_days_ago(1)
    )
    assert [finished_episode_days(weekly, number) for number in (12, 11, 1, None, 13)] == [1, 8, 78, 1, 1]
    at_once = LibraryAnime(
        media_id=2, title="At once", episodes=8, start_date=_days_ago(2), end_date=_days_ago(2)
    )
    assert finished_episode_days(at_once, 1) == 2
    no_start = LibraryAnime(media_id=3, title="Show", episodes=12, end_date=_days_ago(0))
    assert finished_episode_days(no_start, 10) == 14
    assert finished_episode_days(LibraryAnime(media_id=4, title="Old", episodes=12), 12) is None


@pytest.mark.parametrize(("ended", "episode", "hours"), [(1, 12, 1 / 6), (1, 11, 1), (400, 12, 24)])
def test_the_last_episode_is_not_an_archive_on_the_day_it_airs(
    tmp_path, monkeypatch, ended, episode, hours
) -> None:
    from tests.test_fix_review_downloads import _FakePrepare, _manager

    manager = _manager(tmp_path)
    manager.config.agent.subtitle_poll_minutes = 10
    manager.db.upsert_anime(
        LibraryAnime(
            media_id=1,
            title="Show",
            status="CURRENT",
            episodes=12,
            media_status="FINISHED",
            end_date=_days_ago(ended),
        )
    )
    video = (tmp_path / f"Show - {episode}.mkv").resolve()
    video.write_bytes(b"video")
    manager.db.upsert_episode(
        LibraryEpisode(
            media_id=1, title="Show", episode=episode, video_path=video, state="waiting_subtitles"
        ),
        downloaded_at=time.time() - 3600,
    )
    manager.db.queue_subtitle_job(video, 1, episode)

    class Worker(_FakePrepare):
        instances = []
        stdout = "SUBTITLE_CANDIDATE_FINGERPRINT=none\nPREPARE_STATUS=waiting_unchanged_candidates\n"

    monkeypatch.setattr("pudge.prepare_worker.subprocess.Popen", Worker)
    assert manager.process_subtitle_jobs(limit=1) == 0
    [job] = manager.db.subtitle_jobs()
    assert float(job["next_check"]) - time.time() == pytest.approx(hours * 3600, abs=60)
