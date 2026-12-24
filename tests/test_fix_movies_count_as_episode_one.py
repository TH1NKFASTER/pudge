"""A movie, or a one-part special, has no episode number in the library: it is episode 1.

* The phone's list took it for "episode 0", not newer than a progress of 0: a ready movie was
  not offered there at all, and one watched there (a personal schedule lists it) was marked
  watched on the Mac but never counted on AniList.
* A finished title downloaded again (Completed & ready on the Mac's Home) was not on the phone.
* Its watched mark taken back on AniList did not reach the Mac, which deleted the file anyway.
* Watched outside Pudge (Completed on AniList), its file stayed on disk for good.
* A one-part OVA, special or ONA: Home offered its download beside the ready file, and the
  automatic search looked for (and could download) a second copy, also of a movie being watched.
Invented data only.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from pudge import extra_files
from pudge.manager_models import LibraryAnime, LibraryEpisode
from test_fix_anilist_outage_queue import _episode_row, _iphone, _Refusing
from test_fix_home_movie_download import _api, _cards, _home
from test_fix_rewatch_download_kept import HASH, MEDIA, _manager


class _Counting(_Refusing):
    calls: list[tuple[int, int]] = []

    def update_progress(self, media_id, progress, *_args, **_kwargs):
        self.calls.append((media_id, progress))
        return {"updated": True, "progress": progress, "status": "COMPLETED", "reason": "updated"}


def _unnumbered(service, *, form: str, episodes: int | None) -> None:
    with service.db.connect() as conn:
        conn.execute(
            "UPDATE anime SET format=?,episodes=?,progress=0,status='PLANNING'",
            (form, episodes),
        )
        conn.execute("UPDATE episodes SET episode=NULL,media_episode=NULL")


@pytest.mark.parametrize("form,episodes", [("MOVIE", 1), ("MOVIE", None), ("OVA", 1), ("SPECIAL", 1)])
def test_it_is_listed_as_episode_one_and_counts(tmp_path, monkeypatch, form, episodes) -> None:
    service, episode = _iphone(tmp_path, monkeypatch, _Counting)
    monkeypatch.setattr(_Counting, "calls", [])
    _unnumbered(service, form=form, episodes=episodes)

    listed = service.media.episodes()["items"]
    assert [(item["id"], item["number"]) for item in listed] == [(episode, 1)]
    assert service.media.episode(episode)["number"] == 1

    answer = service.media.episode_watched(episode, {"duration": 7000, "activeSeconds": 6000})
    assert answer["ok"] is True and answer["anilist"] == "updated"
    assert _Counting.calls == [(5, 1)]
    assert _episode_row(service, episode)["state"] == "watched"
    assert service.db.get_anime(5).status == "COMPLETED"
    assert service.media.episodes()["items"] == []  # watched: its file waits for its deletion


def test_a_series_file_without_a_number_is_not_episode_one(tmp_path, monkeypatch) -> None:
    service, episode = _iphone(tmp_path, monkeypatch, _Counting)
    monkeypatch.setattr(_Counting, "calls", [])
    _unnumbered(service, form="TV", episodes=12)

    assert service.media.episodes()["items"] == []
    service.media.episode_watched(episode, {"duration": 1400, "activeSeconds": 1300})
    assert _Counting.calls == []


@pytest.mark.parametrize(
    "status,progress,listed",
    [
        ("COMPLETED", 12, True),  # downloaded again to be watched again
        ("PAUSED", 12, True),
        ("PLANNING", 0, True),
        ("CURRENT", 12, False),
        ("REPEATING", 2, False),  # watched again up to here
        ("REPEATING", 1, True),
        ("DROPPED", 0, False),
    ],
)
def test_a_finished_title_downloaded_again_is_offered(
    tmp_path, monkeypatch, status, progress, listed
) -> None:
    service, episode = _iphone(tmp_path, monkeypatch, _Counting)
    with service.db.connect() as conn:
        conn.execute("UPDATE anime SET episodes=12,status=?,progress=?", (status, progress))
    assert [item["id"] for item in service.media.episodes()["items"]] == ([episode] if listed else [])


# --------------------------------------------------------------- the Mac


def _file(
    tmp_path: Path,
    *,
    form: str,
    episodes: int,
    status: str,
    progress: int,
    name: str = "Invented (1080p).mkv",
):
    manager = _manager(tmp_path)
    manager.db.upsert_anime(
        LibraryAnime(
            media_id=MEDIA, title="Invented", status=status, progress=progress, episodes=episodes, format=form
        )
    )
    video = manager.config.library.root_dir / "Invented" / name
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video")
    long_ago = time.time() - 30 * 86400
    os.utime(video, (long_ago, long_ago))
    manager.db.upsert_episode(
        LibraryEpisode(MEDIA, "Invented", None, video, state="ready", torrent_hash=HASH),
        downloaded_at=long_ago,
    )
    return manager, video


def test_a_movie_mark_taken_back_on_anilist_keeps_the_file(tmp_path) -> None:
    manager, video = _file(tmp_path, form="MOVIE", episodes=1, status="COMPLETED", progress=1)
    manager.db.schedule_cleanup(video, 2, media_id=MEDIA)
    assert manager.db.reconcile_anilist_progress(MEDIA, 1) == 0
    assert manager.db.reconcile_anilist_progress(MEDIA, 0) == 1
    row = manager.db.episode_by_path(video)
    assert (row.state, row.watched_at, row.delete_after) == ("ready", None, None)


def test_a_movie_watched_elsewhere_is_cleaned_up(tmp_path) -> None:
    manager, video = _file(tmp_path, form="MOVIE", episodes=1, status="COMPLETED", progress=1)
    assert manager._reconcile_managed_episodes_behind_anilist_progress() == 1
    row = manager.db.episode_by_path(video)
    assert row.state == "watched" and row.delete_after is not None


def test_an_extra_beside_it_and_a_series_file_without_a_number_stay(tmp_path) -> None:
    manager, video = _file(tmp_path / "ova", form="OVA", episodes=1, status="COMPLETED", progress=1)
    manager.db.set_state(extra_files.kept_state_key(video), "1")
    assert manager._reconcile_managed_episodes_behind_anilist_progress() == 0
    manager, video = _file(
        tmp_path / "nc", form="OVA", episodes=1, status="COMPLETED", progress=1, name="Invented - NCOP.mkv"
    )
    assert manager._reconcile_managed_episodes_behind_anilist_progress() == 0
    manager, _video = _file(tmp_path / "tv", form="TV", episodes=12, status="COMPLETED", progress=12)
    assert manager._reconcile_managed_episodes_behind_anilist_progress() == 0


ONE = 77


def _title(api, *, form: str, status: str = "CURRENT", episodes: int | None = 1) -> None:
    api.manager.db.upsert_anime(
        LibraryAnime(
            media_id=ONE,
            title="Invented Train",
            titles=["Invented Train"],
            status=status,
            progress=0,
            episodes=episodes,
            format=form,
            media_status="FINISHED",
        )
    )


def _scanned(api, *names: str) -> list[Path]:
    folder = Path(api.config.library.root_dir) / "Invented Train"
    folder.mkdir(parents=True)
    videos = [folder / name for name in names]
    for video in videos:
        video.write_bytes(b"video")
        video.with_suffix(".ja.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n", encoding="utf-8"
        )
    api.manager.scan_library()
    return videos


@pytest.mark.parametrize("form", ["OVA", "SPECIAL", "ONA", "TV", "MOVIE"])
@pytest.mark.parametrize("status", ["CURRENT", "PLANNING"])
def test_a_ready_one_part_file_is_ready_on_home_and_not_searched_again(
    tmp_path, monkeypatch, form, status
) -> None:
    """Home offered to download it (a movie apart), the automatic search looked for a second copy."""
    api = _api(tmp_path)
    _title(api, form=form, status=status)
    (video,) = _scanned(api, "[Grp] Invented Train (BD 1080p).mkv")
    row = api.manager.db.episode_by_path(video)
    assert (row.media_id, row.episode, row.state) == (ONE, None if form == "MOVIE" else 1, "ready")
    assert [key for key, _card in _cards(_home(api), ONE)] == ["completed_ready"]

    manager = api.manager
    manager.config.nyaa.enabled = manager.config.nyaa.auto_download_current = True
    searched = []
    monkeypatch.setattr(manager, "downloads_configured", lambda: True)
    monkeypatch.setattr(manager, "_storage_can_accept", lambda *_a, **_k: True)
    monkeypatch.setattr(manager, "search_releases", lambda *a, **k: searched.append(k) or [])
    manager.auto_search_current()
    assert searched == []


def test_an_extra_is_not_the_one_part_file_and_two_files_are_not_guessed(tmp_path) -> None:
    api = _api(tmp_path / "one")
    _title(api, form="OVA")
    videos = _scanned(api, "Invented Train - NCOP [BD].mkv", "Invented Train [BD].mkv")
    assert [api.manager.db.episode_by_path(video).episode for video in videos] == [None, 1]
    api = _api(tmp_path / "two")
    _title(api, form="OVA")
    videos = _scanned(api, "Invented Train [BD].mkv", "Invented Train [WEB].mkv")
    assert [api.manager.db.episode_by_path(video).episode for video in videos] == [None, None]
    assert [key for key, _card in _cards(_home(api), ONE)] == ["completed_ready"]
