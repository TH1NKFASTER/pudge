"""An episode that plays unsynced subtitles until it has better ones does not become Ready with them.

The automatic check for better subtitles took such episodes too. It found none, put "the present
ones" back as a Ready selection, and the episode was offered as Ready with subtitles on another
clock. Invented data only.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from pudge.config import AppConfig
from pudge.manager import AnimeManager
from pudge.manager_models import LibraryAnime, LibraryEpisode

TEXT = "1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n"


@pytest.fixture
def manager(tmp_path: Path) -> AnimeManager:
    config = AppConfig()
    config.config_path = tmp_path / "config.toml"
    config.library.database_path = tmp_path / "library.sqlite3"
    config.library.root_dir = tmp_path / "library"
    config.paths.cache_dir = tmp_path / "cache"
    config.jimaku.api_key = "key"
    manager = AnimeManager(config, log=lambda _message: None)
    manager.db.upsert_anime(LibraryAnime(media_id=5, title="Invented", status="CURRENT", episodes=12))
    return manager


def _episode(manager: AnimeManager, tmp_path: Path) -> tuple[Path, Path]:
    video, subtitle = tmp_path / "Invented - 01.mkv", tmp_path / "raw.ja.srt"
    video.write_bytes(b"video")
    subtitle.write_text(TEXT, encoding="utf-8")
    manager.db.upsert_episode(LibraryEpisode(5, "Invented", 1, video, state="waiting_subtitles"))
    manager.db.queue_subtitle_job(video, 5, 1, delay_seconds=6 * 3600, error="not synchronized")
    return video, subtitle


@pytest.mark.parametrize("state", ["couldnt_sync", "waiting_text_subtitles"])
def test_unsynced_subtitles_are_not_checked_as_a_selection(manager, tmp_path: Path, state: str) -> None:
    video, subtitle = _episode(manager, tmp_path)
    if state == "couldnt_sync":
        manager.db.set_couldnt_sync_subtitle(video, subtitle, origin="jimaku")
    else:
        manager.db.set_waiting_text_subtitles(video, subtitle, None)
    before = [dict(row) for row in manager.db.subtitle_jobs()]

    assert manager.schedule_subtitle_upgrades() == 0

    row = manager.db.episode_by_path(video)
    assert (row.state, row.subtitle_path) == (state, subtitle)
    assert [dict(row) for row in manager.db.subtitle_jobs()] == before  # its own search goes on
    assert manager.db.get_state(manager._subtitle_upgrade_state_key(video), "") == ""


def test_the_check_the_user_asks_for_starts_its_own_search_at_once(manager, tmp_path: Path) -> None:
    video, subtitle = _episode(manager, tmp_path)
    manager.db.set_couldnt_sync_subtitle(video, subtitle, origin="jimaku")

    assert manager.schedule_subtitle_upgrades(force=True) == 1

    (job,) = manager.db.subtitle_jobs()
    assert job["state"] == "pending" and job["next_check"] <= time.time()
    assert manager.db.episode_by_path(video).state == "couldnt_sync"
    assert manager.db.get_state(manager._subtitle_upgrade_state_key(video), "") == ""


def test_a_ready_episode_is_still_checked(manager, tmp_path: Path) -> None:
    video, subtitle = _episode(manager, tmp_path)
    manager.db.set_subtitle_ready(video, subtitle, None, origin="jimaku")
    assert manager.schedule_subtitle_upgrades() == 1
