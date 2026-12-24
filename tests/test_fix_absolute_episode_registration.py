"""User: "почему не удалились до сих пор эти серии?" (Black Clover 2nd Season E9, watched).

"[SubsPlease] Black Clover - 179" is E9: the search downloaded it for episode 9, but its absolute
number has no local mapping without the network (a season of unknown length). Review round 12
taught the completed-download check that a single-episode download's own episode is its row's;
the registration of the download still placed the file at no episode. Each registration (after
a library scan, on polls) wrote it as a file of no episode and queued its subtitles for "Black
Clover episode 179", then the repair wrote episode 9 back: its Watched mark did not hold, so it
was never deleted, and E9 and E11 ("- 181") were prepared again about once a minute.

A row that already has the download's own episode (written from it by that repair) stands now:
the registration does not write it over with a number it cannot prove.

Behind it (the database): the record of E2 (its own file deleted after watching, Oct 10) had
taken E9's file for its payload. aria2's recovery of a finished torrent it no longer knows
took the one video left in the folder; the record of E2 and the download of E9 then fought for
the file's row on every poll. And every sync gave such a recovered torrent "now" as its time of
completion, so E9 always looked downloaded after AniList counted it: never inferred watched.
A lone video of another release is not taken; a file that is another download's release stays
that download's (a record left with none is forgotten, no file touched); a completion time not
known is the payload's own; a download time never comes after the file was written.
Invented data only.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from pudge.manager import AnimeManager
from pudge.manager_models import DownloadItem, LibraryAnime, LibraryEpisode
from pudge.providers.aria2 import Aria2Client
from test_fix_review_round12 import MEDIA, _manager


def _download(manager: AnimeManager, *, release: int, file_release: int, row_state: str | None) -> Path:
    folder = manager.config.library.root_dir / "Show 2nd Season"
    folder.mkdir(exist_ok=True)
    video = folder / f"[SubsPlease] Show - {file_release} (1080p) [3F5C3C5F].mkv"
    video.write_bytes(b"video")
    torrent_hash = "eb" * 20
    if row_state is not None:
        watched = row_state == "watched"
        manager.db.upsert_episode(
            LibraryEpisode(
                media_id=MEDIA,
                title="Show 2nd Season",
                episode=9,
                media_episode=9,
                release_episode=release,
                video_path=video.resolve(),
                subtitle_path=None,
                state=row_state,
                torrent_hash=torrent_hash,
                watched_at=time.time() - 3600 if watched else None,
                delete_after=time.time() + 20 * 3600 if watched else None,
            ),
            downloaded_at=10.0,
        )
    manager.db.upsert_download(
        DownloadItem(
            torrent_hash=torrent_hash,
            name=f"[SubsPlease] Show - {release} (1080p) [3F5C3C5F].mkv",
            state="complete",
            progress=1.0,
            save_path=str(folder),
            content_path=str(video.resolve()),
            media_id=MEDIA,
            episode=9,
            media_episode=9,
            release_episode=release,
            completed_on=10,
        )
    )
    return video


def _jobs(manager: AnimeManager, video: Path) -> list:
    return [job for job in manager.db.subtitle_jobs() if str(job["video_path"]) == str(video.resolve())]


def test_a_watched_episode_stays_watched_and_due_for_deletion(tmp_path: Path, monkeypatch) -> None:
    probes: list[str] = []
    manager = _manager(tmp_path, monkeypatch, probes)
    video = _download(manager, release=179, file_release=179, row_state="watched")
    before = manager.db.episode_by_path(video.resolve())
    item = next(d for d in manager.db.downloads() if d.media_id == MEDIA)
    for _ in range(3):
        manager._register_completed_download(item)  # as after a library scan
        manager.reconcile_completed_download_rows_from_poll()
        manager.reconcile_completed_download_rows()
    row = manager.db.episode_by_path(video.resolve())
    assert (row.media_episode, row.release_episode, row.state) == (9, 179, "watched")
    assert (row.watched_at, row.delete_after) == (before.watched_at, before.delete_after)
    assert _jobs(manager, video) == []  # no subtitles prepared for "episode 179"
    assert probes == []


def test_the_row_written_from_the_download_stands(tmp_path: Path, monkeypatch, caplog) -> None:
    manager = _manager(tmp_path, monkeypatch, [])
    video = _download(manager, release=179, file_release=179, row_state=None)
    item = next(d for d in manager.db.downloads() if d.media_id == MEDIA)
    manager.reconcile_completed_download_rows()  # the repair writes the download's own episode
    row = manager.db.episode_by_path(video.resolve())
    assert (row.media_id, row.media_episode, row.release_episode) == (MEDIA, 9, 179)
    jobs = [(job["episode"], job["state"], job["attempts"]) for job in _jobs(manager, video)]
    caplog.clear()
    with caplog.at_level(logging.INFO):
        for _ in range(3):
            manager._register_completed_download(item)
            manager.reconcile_completed_download_rows_from_poll()
    row = manager.db.episode_by_path(video.resolve())
    assert (row.media_episode, row.release_episode) == (9, 179)
    # Not written as a file of no episode again (its identity failed on every pass).
    assert "FALLBACK step=identity.record" not in caplog.text
    assert [
        (job["episode"], job["state"], job["attempts"]) for job in _jobs(manager, video)
    ] == jobs  # nothing queued again


def test_a_stale_record_of_another_episode_lets_go_of_the_file(tmp_path: Path, monkeypatch) -> None:
    manager = _manager(tmp_path, monkeypatch, [])
    video = _download(manager, release=179, file_release=179, row_state="watched")
    before = manager.db.episode_by_path(video.resolve())
    stale = "5d" * 20  # episode 2: its own file deleted after watching, its record took E9's file
    manager.db.upsert_download(
        DownloadItem(
            torrent_hash=stale,
            name="[Erai-raws] Show 2nd Season - 02 [1080p][099514FD]",
            state="complete",
            progress=1.0,
            save_path=str(video.parent),
            content_path=str(video.resolve()),
            media_id=MEDIA,
            episode=2,
            media_episode=2,
            release_episode=2,
            completed_on=10,
        )
    )
    for _ in range(3):
        manager.reconcile_completed_download_rows_from_poll()
        manager.reconcile_completed_download_rows()
    row = manager.db.episode_by_path(video.resolve())
    assert (row.media_episode, row.release_episode, row.state) == (9, 179, "watched")
    assert (row.delete_after, row.torrent_hash) == (before.delete_after, before.torrent_hash)
    assert _jobs(manager, video) == []
    assert manager.db.download_by_hash(stale) is None  # forgotten: off the torrent list
    assert video.is_file()  # no file touched


def _client(tmp_path: Path) -> Aria2Client:
    return Aria2Client(state_dir=tmp_path / "aria2", auto_start=False)


def test_aria2_takes_no_other_release_for_a_finished_torrent(tmp_path: Path) -> None:
    folder = tmp_path / "Show 2nd Season"
    folder.mkdir()
    (folder / "[SubsPlease] Show - 179 (1080p) [3F5C3C5F].mkv").write_bytes(b"x" * 4096)
    meta = {
        "title": "[Erai-raws] Show 2nd Season - 02 [1080p][099514FD]",
        "save_path": str(folder),
        "media_id": MEDIA,
        "episode": 2,
        "release_episode": 2,
        "info_hash": "5d" * 20,
    }
    client = _client(tmp_path)
    try:
        assert client._orphaned_completed_item("gid-2", dict(meta)) is None
        # Its own file is still taken, with the time it was written as its completion.
        own = folder / "[Erai-raws] Show 2nd Season - 02 [1080p][099514FD].mkv"
        own.write_bytes(b"y" * 4096)
        (folder / "[SubsPlease] Show - 179 (1080p) [3F5C3C5F].mkv").unlink()
        os.utime(own, (1_700_000_000, 1_700_000_000))
        item = client._orphaned_completed_item("gid-2", dict(meta))
        assert item is not None and Path(item.content_path).name == own.name
        assert item.completed_on == 1_700_000_000
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - the stub HTTP client of the offline tests
            pass


def test_a_file_written_before_the_count_is_inferred_watched(tmp_path: Path, monkeypatch) -> None:
    manager = _manager(tmp_path, monkeypatch, [])
    manager.db.upsert_anime(
        LibraryAnime(media_id=MEDIA, title="Show 2nd Season", status="CURRENT", progress=10)
    )
    video = _download(manager, release=179, file_release=179, row_state="ready")
    now = time.time()
    counted = now - 14 * 86400  # AniList counted 9 two weeks ago
    manager.db.set_state(
        f"anilist_progress_marks_v1:{MEDIA}", json.dumps([[9, counted], [10, counted + 3600]])
    )
    os.utime(video, (counted - 86400, counted - 86400))  # the file was written the day before
    with manager.db.connect() as conn:  # the download time a sync moved to "now"
        conn.execute("UPDATE episodes SET downloaded_at=? WHERE video_path=?", (now, str(video.resolve())))
    assert manager._reconcile_managed_episodes_behind_anilist_progress() == 1
    row = manager.db.episode_by_path(video.resolve())
    assert row.state == "watched" and row.delete_after is not None
