"""An episode's file replaced by a better release (or deleted) does not take its watch along.

* A better release that got ready while the old copy was open in mpv replaced it at once: the
  library row went with the file, so the rest of the episode was no longer counted (statistics,
  the watched mark). Upgrades come 10-20 minutes after a release, when it is being watched.
* The place and the watched parts of the old copy were lost: the new one started from 0:00, and
  one already watched came back unwatched and was never cleaned up.
* An upgrade still on its way when its episode was watched went on, and stayed on disk as a new
  "ready" copy of a watched episode.
* An iPhone/iPad that had downloaded the old copy sent its place, its watched mark and its
  statistics for a row that no longer existed: "This episode is no longer on the Mac", a final
  answer, so AniList and Statistics never got them. The same after deleting an episode on the Mac.
Invented data only.
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from pudge import gone_episodes, watch_coverage
from pudge.consumption import ConsumptionLedger
from pudge.foreground import clear_foreground, mark_foreground
from pudge.iphone_media import MediaError
from pudge.manager_models import LibraryEpisode
from test_fix_anilist_outage_queue import _Refusing, _episode_row, _iphone
from test_fix_upgrade_and_watched_import import _new_copy, _upgrade_manager


class _Counting(_Refusing):
    def update_progress(self, media_id, progress, *_args, **_kwargs):
        return {"updated": True, "progress": progress, "status": "CURRENT", "reason": "updated"}


def _played(manager, video: Path, position: float, seconds: float, *, ago: float = 3600.0) -> None:
    manager.db.record_playback(video, position, 1440.0, seconds)
    with manager.db.connect() as conn:
        conn.execute(
            "UPDATE episodes SET playback_updated_at=? WHERE video_path=?", (time.time() - ago, str(video))
        )


# --------------------------------------------------------------- the Mac


def test_the_copy_open_in_mpv_is_replaced_after_it_was_watched(tmp_path: Path, monkeypatch) -> None:
    manager, client = _upgrade_manager(tmp_path, monkeypatch)
    old = tmp_path / "Upgrade Show - 05.mkv"
    _new_copy(manager, tmp_path, state="ready", subtitle=True)
    cache = Path(manager.config.paths.cache_dir)

    mark_foreground(cache, video=old)
    try:
        assert manager.finalize_ready_upgrades() == 0
        assert manager.reconcile_duplicate_versions() == 0
        assert old.is_file() and client.deleted == []
    finally:
        clear_foreground(cache)
    assert manager.finalize_ready_upgrades() == 1
    assert not old.exists() and client.deleted == ["oldhash"]


@pytest.mark.parametrize("finish", ["finalize_ready_upgrades", "reconcile_duplicate_versions"])
def test_a_copy_played_on_a_phone_minutes_ago_is_replaced_later(
    tmp_path: Path, monkeypatch, finish: str
) -> None:
    manager, _client = _upgrade_manager(tmp_path, monkeypatch)
    old = tmp_path / "Upgrade Show - 05.mkv"
    _new_copy(manager, tmp_path, state="ready", subtitle=True)
    _played(manager, old, 600.0, 0.0, ago=60.0)
    assert getattr(manager, finish)() == 0
    assert old.is_file()
    _played(manager, old, 700.0, 0.0)
    assert getattr(manager, finish)() == 1


@pytest.mark.parametrize("finish", ["finalize_ready_upgrades", "reconcile_duplicate_versions"])
def test_the_place_goes_to_the_better_copy(tmp_path: Path, monkeypatch, finish: str) -> None:
    manager, _client = _upgrade_manager(tmp_path, monkeypatch)
    old = tmp_path / "Upgrade Show - 05.mkv"
    new = _new_copy(manager, tmp_path, state="ready", subtitle=True)
    _played(manager, old, 600.0, 590.0)
    watch_coverage.record(manager.db, old, [(0.0, 600.0)], duration=1440.0)

    assert getattr(manager, finish)() == 1

    row = manager.db.episode_by_path(new)
    assert (row.playback_position, row.playback_duration) == (600.0, 1440.0)
    assert manager.db.playback_evidence(new)["active_seconds"] == 590.0
    assert watch_coverage.coverage(manager.db, new) == 600.0
    assert watch_coverage.coverage(manager.db, old) == 0.0


def test_a_later_place_in_the_new_copy_stays(tmp_path: Path, monkeypatch) -> None:
    manager, _client = _upgrade_manager(tmp_path, monkeypatch)
    old = tmp_path / "Upgrade Show - 05.mkv"
    new = _new_copy(manager, tmp_path, state="ready", subtitle=True)
    _played(manager, old, 600.0, 590.0)
    _played(manager, new, 900.0, 200.0, ago=1800.0)

    assert manager.finalize_ready_upgrades() == 1
    assert manager.db.episode_by_path(new).playback_position == 900.0
    assert manager.db.playback_evidence(new)["active_seconds"] == 790.0


def test_a_copy_watched_while_its_upgrade_came_makes_that_watched(tmp_path: Path, monkeypatch) -> None:
    """It stayed "ready" for good: downloaded after AniList had counted the episode."""
    manager, _client = _upgrade_manager(tmp_path, monkeypatch)
    old = tmp_path / "Upgrade Show - 05.mkv"
    new = _new_copy(manager, tmp_path, state="ready", subtitle=True)
    manager.db.schedule_cleanup(old, 24, media_id=700, episode=5)

    assert manager.finalize_ready_upgrades() == 1
    with manager.db.connect() as conn:
        row = conn.execute(
            "SELECT state,watched_at,delete_after FROM episodes WHERE video_path=?", (str(new),)
        ).fetchone()
    assert row["state"] == "watched"
    assert row["delete_after"] == pytest.approx(row["watched_at"] + 24 * 3600, abs=2)


def test_a_better_copy_picked_after_the_watch_is_for_a_rewatch(tmp_path: Path, monkeypatch) -> None:
    manager, _client = _upgrade_manager(tmp_path, monkeypatch)
    old = tmp_path / "Upgrade Show - 05.mkv"
    new = _new_copy(manager, tmp_path, state="ready", subtitle=True)
    manager.db.schedule_cleanup(old, 24, media_id=700, episode=5)
    with manager.db.connect() as conn:
        conn.execute("UPDATE episodes SET watched_at=watched_at-7200 WHERE video_path=?", (str(old),))

    assert manager.finalize_ready_upgrades() == 1
    assert manager.db.episode_by_path(new).state == "ready"


def _watched(manager, video: Path, *, ago: float = 0.0) -> None:
    manager.db.schedule_cleanup(video, 24, media_id=700, episode=5)
    with manager.db.connect() as conn:
        conn.execute("UPDATE episodes SET watched_at=watched_at-? WHERE video_path=?", (ago, str(video)))


@pytest.mark.parametrize("arrived", [False, True])
def test_an_upgrade_not_ready_when_its_episode_was_watched_is_given_up(
    tmp_path: Path, monkeypatch, arrived: bool
) -> None:
    """Prepared later, it was a "ready" copy of a watched episode that nothing deleted."""
    manager, client = _upgrade_manager(tmp_path, monkeypatch)
    old = tmp_path / "Upgrade Show - 05.mkv"
    new = _new_copy(manager, tmp_path, state="waiting_subtitles", subtitle=False)
    client.listed.append(manager.db.download_by_hash("newhash"))
    monkeypatch.setattr(
        client,
        "delete",
        lambda value, *, delete_files=True: (
            client.deleted.append((value, delete_files)),
            client.listed.remove(next(item for item in client.listed if item.torrent_hash == value)),
        ),
    )
    if not arrived:  # still downloading: no library row yet
        manager.db.delete_episode_record(new)
        manager.db.upsert_download(replace(manager.db.download_by_hash("newhash"), progress=0.4))
    assert manager.finalize_ready_upgrades() == 0 and client.deleted == []
    _watched(manager, old)

    assert manager.finalize_ready_upgrades() == 0
    assert client.deleted == [("newhash", True)]
    assert manager.db.pending_upgrades() == [] and manager.db.download_by_hash("newhash") is None
    assert manager.db.episode_by_path(new) is None and old.is_file()


def test_an_upgrade_for_a_rewatch_goes_on(tmp_path: Path, monkeypatch) -> None:
    manager, client = _upgrade_manager(tmp_path, monkeypatch)
    _new_copy(manager, tmp_path, state="waiting_subtitles", subtitle=False)
    _watched(manager, tmp_path / "Upgrade Show - 05.mkv", ago=7200.0)
    assert manager.finalize_ready_upgrades() == 0
    assert client.deleted == [] and len(manager.db.pending_upgrades()) == 1


def test_an_upgrade_ready_after_the_watched_copy_was_deleted_is_watched_too(
    tmp_path: Path, monkeypatch
) -> None:
    manager, _client = _upgrade_manager(tmp_path, monkeypatch)
    old = tmp_path / "Upgrade Show - 05.mkv"
    new = _new_copy(manager, tmp_path, state="ready", subtitle=True)
    _watched(manager, old)
    old.unlink()
    manager.db.delete_torrent_records("oldhash")

    assert manager.finalize_ready_upgrades() == 1
    assert manager.db.episode_by_path(new).state == "watched"


def _of_the_same_pack(manager, tmp_path: Path) -> dict[Path, int]:
    """Episodes 6 and 7 came with episode 5 in the pack "oldhash"."""
    rows = {}
    for episode in (6, 7):
        video = tmp_path / f"Upgrade Show - {episode:02d}.mkv"
        video.write_bytes(b"old")
        manager.db.upsert_episode(
            LibraryEpisode(700, "Upgrade Show", episode, video, state="ready", torrent_hash="oldhash")
        )
        _played(manager, video, 300.0, 290.0)
        rows[video] = _row(manager, video)["id"]
    return rows


def _row(manager, video: Path):
    with manager.db.connect() as conn:
        return conn.execute("SELECT * FROM episodes WHERE video_path=?", (str(video),)).fetchone()


@pytest.mark.parametrize("known", [True, False])
def test_a_better_copy_of_one_episode_leaves_the_rest_of_its_pack(
    tmp_path: Path, monkeypatch, known: bool
) -> None:
    """The client had let the pack go (one of its episodes was watched and deleted): replacing
    one more dropped the rows of all of it, their files stayed on disk without place, subtitles
    and watched mark. ``known``: the old copy itself was there still, or deleted in Finder."""
    manager, client = _upgrade_manager(tmp_path, monkeypatch, listed=[])
    old = tmp_path / "Upgrade Show - 05.mkv"
    rest = _of_the_same_pack(manager, tmp_path)
    _new_copy(manager, tmp_path, state="ready", subtitle=True)
    if not known:
        old.unlink()
        manager.db.delete_episode_record(old)

    assert manager.finalize_ready_upgrades() == 1
    assert not old.exists() and client.deleted == [] and _row(manager, old) is None
    for video, number in rest.items():
        row = _row(manager, video)
        assert video.is_file() and row["id"] == number
        assert (row["state"], row["playback_position"]) == ("ready", 300.0)


def test_rows_of_a_removed_torrent_stay_while_their_files_do(tmp_path: Path, monkeypatch) -> None:
    manager, _client = _upgrade_manager(tmp_path, monkeypatch)
    rest = list(_of_the_same_pack(manager, tmp_path))
    rest[0].unlink()
    manager.db.delete_torrent_records("oldhash")
    assert _row(manager, rest[0]) is None and _row(manager, rest[1])["state"] == "ready"
    assert manager.db.download_by_hash("oldhash") is None
    # Told to delete the files too: qBittorrent does it a moment after it answered.
    manager.db.delete_torrent_records("oldhash", files_too=True)
    assert _row(manager, rest[1]) is None


def test_rows_of_files_on_an_unplugged_drive_stay(tmp_path: Path, monkeypatch) -> None:
    manager, _client = _upgrade_manager(tmp_path, monkeypatch)
    away, gone = list(_of_the_same_pack(manager, tmp_path))
    away.unlink()
    gone.unlink()
    monkeypatch.setattr("pudge.config._on_absent_volume", lambda path: path == away)
    manager.db.delete_torrent_records("oldhash")
    assert _row(manager, away)["playback_position"] == 300.0 and _row(manager, gone) is None


def test_playlists_play_the_better_copy(tmp_path: Path, monkeypatch) -> None:
    manager, _client = _upgrade_manager(tmp_path, monkeypatch)
    old = tmp_path / "Upgrade Show - 05.mkv"
    new = _new_copy(manager, tmp_path, state="ready", subtitle=True)
    with manager.db.connect() as conn:
        conn.execute("INSERT INTO playlists(id,name,created_at,updated_at) VALUES(1,'L',0,0)")
        conn.execute(
            "INSERT INTO playlist_items(playlist_id,media_id,episode,video_path,position,created_at,updated_at) "
            "VALUES(1,700,5,?,0,0,0)",
            (str(old),),
        )
    assert manager.finalize_ready_upgrades() == 1
    with manager.db.connect() as conn:
        assert [row[0] for row in conn.execute("SELECT video_path FROM playlist_items")] == [str(new)]


def test_a_watched_episode_open_again_is_not_deleted(tmp_path: Path, monkeypatch) -> None:
    manager, _client = _upgrade_manager(tmp_path, monkeypatch)
    manager.config.qbittorrent.enabled = False  # the file alone, no torrent client to ask
    video = tmp_path / "Upgrade Show - 05.mkv"
    manager.db.schedule_cleanup(video, 0, media_id=700, episode=5)
    cache = Path(manager.config.paths.cache_dir)
    mark_foreground(cache, video=video)
    try:
        assert manager.cleanup() == 0 and video.is_file()
    finally:
        clear_foreground(cache)
    _played(manager, video, 300.0, 0.0, ago=30.0)  # on a phone
    assert manager.cleanup() == 0 and video.is_file()
    _played(manager, video, 300.0, 0.0)
    assert manager.cleanup() == 1 and not video.exists()


# ------------------------------------------------------------- the iPhone


def _replaced(service, tmp_path: Path, episode: int, *, end: int | None = None) -> tuple[Path, int]:
    """The better copy's row in place of ``episode``'s."""
    old = Path(_episode_row(service, episode)["video_path"])
    new = tmp_path / "ep better.mkv"
    new.write_bytes(b"y")
    with service.db.connect() as conn:
        number = conn.execute(
            "INSERT INTO episodes(media_id,title,episode,media_episode_end,video_path,state,updated_at) "
            "VALUES(5,'Ep',2,?,?,'ready',0)",
            (end, str(new)),
        ).lastrowid
    service.db.delete_episode_record(old)
    return new, int(number)


def test_a_watch_of_the_replaced_copy_counts_for_the_new_one(tmp_path: Path, monkeypatch) -> None:
    service, episode = _iphone(tmp_path, monkeypatch, _Counting)
    new, number = _replaced(service, tmp_path, episode)

    result = service.media.episode_watched(episode, {"duration": 1400, "activeSeconds": 1000})

    assert result["ok"] is True and result["anilist"] == "updated"
    assert service.db.get_anime(5).progress == 2
    assert _episode_row(service, number)["state"] == "watched"
    # The Mac's files are asked for by their own number only.
    with pytest.raises(MediaError):
        service.media._episode_row(episode)


def test_the_place_in_the_replaced_copy_goes_to_the_new_one(tmp_path: Path, monkeypatch) -> None:
    service, episode = _iphone(tmp_path, monkeypatch, _Counting)
    new, _number = _replaced(service, tmp_path, episode)

    answer = service.media.episode_position(
        episode, {"seconds": 500, "duration": 1400, "observedAt": time.time() - 5, "ranges": [[0, 500]]}
    )

    assert answer["ok"] is True
    assert service.db.episode_by_path(new).playback_position == 500.0
    assert watch_coverage.coverage(service.db, new) == 500.0


def test_a_watch_counts_after_the_episode_was_deleted_on_the_mac(tmp_path: Path, monkeypatch) -> None:
    service, episode = _iphone(tmp_path, monkeypatch, _Counting)
    service.db.delete_episode_record(Path(_episode_row(service, episode)["video_path"]))

    result = service.media.episode_watched(episode, {"duration": 1400, "activeSeconds": 1000})
    assert result["ok"] is True and service.db.get_anime(5).progress == 2
    # A number the library never had stays unknown.
    with pytest.raises(MediaError):
        service.media.episode_watched(episode + 1000, {"duration": 1400, "activeSeconds": 1000})


def test_two_episodes_watched_there_are_not_one_here(tmp_path: Path, monkeypatch) -> None:
    """The replaced copy held episodes 2 and 3, the row now in the library only 2."""
    service, episode = _iphone(tmp_path, monkeypatch, _Counting)
    with service.db.connect() as conn:
        conn.execute("UPDATE episodes SET media_episode=2,media_episode_end=3 WHERE id=?", (episode,))
    _replaced(service, tmp_path, episode)

    assert service.media.episode_watched(episode, {"duration": 2800, "activeSeconds": 2000})["ok"] is True
    assert service.db.get_anime(5).progress == 3


def test_its_statistics_are_taken_too(tmp_path: Path, monkeypatch) -> None:
    service, episode = _iphone(tmp_path, monkeypatch, _Counting)
    service.api.consumption = ConsumptionLedger(service.db)
    service.api.logger = SimpleNamespace(info=lambda *_a: None, warning=lambda *_a: None)
    service.db.delete_episode_record(Path(_episode_row(service, episode)["video_path"]))
    now = time.time()
    item = {
        "id": "a" * 32,
        "kind": "anime",
        "item": episode,
        "start": now - 60,
        "end": now - 30,
        "active": 30.0,
        "from": {"seconds": 0},
        "to": {"seconds": 30},
        "timezone": "Asia/Almaty",
        "offset": 18000,
    }
    device = "b" * 32
    assert service.media.record_activity(device, "Phone", [item])["results"][0]["status"] == "applied"
    unknown = {**item, "id": "c" * 32, "item": episode + 1000}
    assert service.media.record_activity(device, "Phone", [unknown])["results"][0]["status"] == "rejected"


def test_records_of_gone_episodes_are_not_kept_for_ever(tmp_path: Path, monkeypatch) -> None:
    service, episode = _iphone(tmp_path, monkeypatch, _Counting)
    service.db.delete_episode_record(Path(_episode_row(service, episode)["video_path"]))
    gone = gone_episodes.find(service.db, episode)
    assert (gone["media_id"], gone["media_episode"] or gone["episode"]) == (5, 2)
    service.db.prune_history(now=time.time() + 30 * 86400)
    assert gone_episodes.find(service.db, episode) is not None
    service.db.prune_history(now=time.time() + 100 * 86400)
    assert gone_episodes.find(service.db, episode) is None
    assert json.dumps(gone)  # plain values only
