"""Review round 8 (library and downloads): rows and packs a scan or an add used to undo.

* A watched (or dropped) folder that holds the library root, e.g. ~/Movies around
  ~/Movies/Pudge: the watched-folder cleanup judged the library's own rows by their file
  names and deleted the ones that did not read like their entry (matched by their folder),
  and the external scan matched the library's files again with the stricter resolver.
* A file in a watched folder the person identified (Identify…) was deleted by the same
  cleanup on every scan and found again, losing its job's state each time.
* qBittorrent race for one episode: a season pack holding it that had no data yet was taken
  for a stalled copy of the request and deleted with its files once a single episode won.
* An add finding a pack that holds the episode wrote the episode's number on the pack's
  row for good (upsert_download keeps the first one).
Invented titles only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import pudge.manager as manager_module
from pudge.config import AppConfig
from pudge.library import user_identity_state_key
from pudge.manager import AnimeManager
from pudge.manager_models import DownloadItem, LibraryAnime, LibraryEpisode, NyaaRelease
from test_fix_duplicate_orphan_batch import MEDIA as PACK_MEDIA
from test_fix_duplicate_orphan_batch import TITLE as PACK_TITLE
from test_fix_duplicate_orphan_batch import _live_pack
from test_fix_duplicate_orphan_batch import _manager as _pack_manager
from test_v0730_acquisition_safety import Backend

MEDIA = 4242
TITLE = "Hoshi no Umi"


def _manager(tmp_path: Path, *, root: Path, watched: list[Path]) -> AnimeManager:
    cfg = AppConfig()
    cfg.config_path = tmp_path / "config.toml"
    cfg.library.database_path = tmp_path / "library.sqlite3"
    cfg.library.root_dir = root
    root.mkdir(parents=True, exist_ok=True)
    cfg.library.cover_cache_dir = tmp_path / "cache" / "covers"
    cfg.paths.cache_dir = tmp_path / "cache"
    cfg.paths.download_dirs = list(watched)
    for folder in watched:
        folder.mkdir(parents=True, exist_ok=True)
    cfg.anilist.enabled = False
    manager = AnimeManager(cfg, log=lambda _message: None)
    manager.db.upsert_anime(
        LibraryAnime(MEDIA, TITLE, titles=[TITLE], status="CURRENT", progress=1, episodes=12, format="TV")
    )
    return manager


def _video(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")
    return path


def test_a_watched_folder_around_the_library_leaves_the_library_rows(tmp_path: Path, monkeypatch) -> None:
    movies = tmp_path / "Movies"
    manager = _manager(tmp_path, root=movies / "Pudge", watched=[movies])
    # Matched by its folder (and sidecar), not by its name.
    video = _video(movies / "Pudge" / TITLE / "Episode 05.mkv")
    manager.db.upsert_episode(LibraryEpisode(MEDIA, TITLE, 5, video, state="waiting_subtitles"))
    scans: list[tuple[Path, tuple[Path, ...]]] = []

    def scan(root, db, **kwargs):
        scans.append((Path(root), tuple(kwargs.get("excluded_paths") or ())))
        return []

    monkeypatch.setattr(manager_module, "scan_library", scan)

    manager._scan_library_uncached()

    row = manager.db.episode_by_path(video)
    assert row is not None and row.media_id == MEDIA
    external = [excluded for root, excluded in scans if root.resolve() == movies.resolve()]
    assert external and (movies / "Pudge").resolve() in external[0]


def test_an_identified_file_in_a_watched_folder_keeps_its_row(tmp_path: Path, monkeypatch) -> None:
    downloads = tmp_path / "Downloads"
    manager = _manager(tmp_path, root=tmp_path / "library", watched=[downloads])
    video = _video(downloads / "[G] Something Else - 01.mkv").resolve()
    manager.db.upsert_episode(LibraryEpisode(MEDIA, TITLE, 1, video, state="waiting_subtitles"))
    manager.db.set_state(user_identity_state_key(video), json.dumps({"media_id": MEDIA, "episode": 1}))
    deleted: list[Path] = []
    real_delete = manager.db.delete_episode_record

    def delete(path):
        deleted.append(Path(path))
        return real_delete(path)

    monkeypatch.setattr(manager.db, "delete_episode_record", delete)

    def scan(root, db, **kwargs):
        # The scan finds the file under the person's choice, as library.scan_library does.
        if Path(root).resolve() == downloads.resolve():
            return [LibraryEpisode(MEDIA, TITLE, 1, video, state="waiting_subtitles")]
        return []

    monkeypatch.setattr(manager_module, "scan_library", scan)

    manager._scan_library_uncached()

    assert video not in deleted
    assert manager.db.episode_by_path(video) is not None


def _pack_release(value: str) -> NyaaRelease:
    return NyaaRelease(
        f"[Group] {PACK_TITLE} - 02 [1080p]", "", "", value, "1 GiB", 1024**3, 300, 10, 0, True, False
    )


def test_the_qbittorrent_race_keeps_a_stalled_pack_that_holds_the_episode(
    tmp_path: Path, monkeypatch
) -> None:
    manager = _pack_manager(tmp_path, backend="qbittorrent")
    backend = Backend("qbittorrent")
    pack = _live_pack(None)
    pack.state, pack.progress = "queuedDL", 0.0  # no data yet: behind qBittorrent's queue
    pack.raw["backend"] = "qbittorrent"
    backend.items["pack"] = pack
    monkeypatch.setattr(manager, "qbt_client", lambda: backend)
    monkeypatch.setattr(manager, "torrent_clients", lambda: [("qbittorrent", backend)])
    monkeypatch.setattr(manager, "ensure_torrent_backend_ready", lambda: None)

    chosen = manager._race_add_candidates(
        PACK_MEDIA,
        [_pack_release("one"), _pack_release("two")],
        episode=2,
        batch=False,
        fast_seconds=0,
        total_seconds=0,
        poll_seconds=0.01,
    )

    assert chosen is not None and chosen.info_hash == "pack"
    assert backend.added == [] and backend.deleted == []
    assert "pack" in backend.items


def test_a_pack_row_never_takes_one_episode_number(tmp_path: Path, monkeypatch) -> None:
    manager = _pack_manager(tmp_path, backend="qbittorrent")
    backend = Backend("qbittorrent")
    pack = _live_pack(None)
    pack.state, pack.progress = "queuedDL", 0.0  # its files not known yet: it may hold episode 2
    pack.raw["backend"] = "qbittorrent"
    backend.items["pack"] = pack
    monkeypatch.setattr(manager, "qbt_client", lambda: backend)
    monkeypatch.setattr(manager, "torrent_clients", lambda: [("qbittorrent", backend)])
    monkeypatch.setattr(manager, "ensure_torrent_backend_ready", lambda: None)

    assert manager.add_release(PACK_MEDIA, _pack_release("one"), episode=2, batch=False) is False

    row = manager.db.download_by_hash("pack")
    assert row is not None and row.is_batch
    assert row.media_episode is None and row.episode is None
    assert backend.added == []
    # A single-episode download found again still gets its numbers.
    single = DownloadItem(
        "single",
        f"[Group] {PACK_TITLE} - 03 [1080p]",
        "downloading",
        0.2,
        "/x",
        "/x",
        media_id=PACK_MEDIA,
        episode=3,
    )
    single.raw["backend"] = "qbittorrent"
    backend.items = {"single": single}
    three = NyaaRelease(
        f"[Group] {PACK_TITLE} - 03 [1080p]", "", "", "single", "1 GiB", 1024**3, 300, 10, 0, True, False
    )
    assert manager.add_release(PACK_MEDIA, three, episode=3, batch=False) is False
    stored = manager.db.download_by_hash("single")
    assert stored is not None and stored.media_episode == 3


def test_cleanup_gives_a_torrent_hash_only_to_a_file_where_the_torrent_put_it(tmp_path: Path) -> None:
    manager = _manager(tmp_path, root=tmp_path / "library", watched=[])
    folder = manager.config.library.root_dir / TITLE
    ours = _video(folder / f"[Grp] {TITLE} - 05 (1080p).mkv")
    theirs = _video(tmp_path / "Downloads" / "Mine" / f"{TITLE} 05.mkv")  # the person's own copy
    manager.db.upsert_download(
        DownloadItem("c" * 40, ours.name, "complete", 1.0, str(folder), str(ours), MEDIA, 5, completed_on=1)
    )
    for video in (ours, theirs):
        manager.db.upsert_episode(
            LibraryEpisode(MEDIA, TITLE, 5, video, state="watched", watched_at=1.0, delete_after=2.0)
        )
    with manager.db.connect() as conn:  # both rows lost their hash (as before an import)
        conn.execute("UPDATE episodes SET torrent_hash=''")

    assert manager._repair_cleanup_torrent_hashes() == 1

    assert manager.db.episode_by_path(ours).torrent_hash == "c" * 40
    assert not manager.db.episode_by_path(theirs).torrent_hash


def test_a_nyaa_publish_time_is_utc_wherever_the_mac_is(tmp_path: Path, monkeypatch) -> None:
    import time as time_module

    manager = _manager(tmp_path, root=tmp_path / "library", watched=[])
    published = time_module.time() - 60.0  # a minute ago
    stamp = time_module.strftime("%a, %d %b %Y %H:%M:%S -0000", time_module.gmtime(published))
    release = NyaaRelease("[G] Show - 01-02 [1080p]", "", "", "d" * 40, "1 GiB", 1, 10, 1, 0, True, False)
    release.published = stamp
    monkeypatch.setenv("TZ", "Asia/Tokyo")  # east of UTC: read as local, it looked 9 h old
    time_module.tzset()
    try:
        assert abs(manager._release_first_seen(release) - published) < 2.0
    finally:
        monkeypatch.undo()
        time_module.tzset()


def test_a_double_episode_file_is_never_replaced_by_a_single_episode(tmp_path: Path) -> None:
    manager = _manager(tmp_path, root=tmp_path / "library", watched=[])
    folder = manager.config.library.root_dir / TITLE
    double = LibraryEpisode(
        MEDIA, TITLE, 1, _video(folder / f"[A] {TITLE} - 01-02.mkv"), state="ready", media_episode_end=2
    )
    single = LibraryEpisode(MEDIA, TITLE, 1, _video(folder / f"[B] {TITLE} - 01.mkv"), state="ready")
    assert double.last_episode == 2
    assert manager._upgrade_may_replace(single, double) is False  # episode 2 has no other copy
    assert manager._holds_no_more_episodes(single, double) is True  # the other way is fine
    assert manager._holds_no_more_episodes(single, single) is True


def test_a_client_that_cannot_be_asked_keeps_the_due_file_of_a_pack(tmp_path: Path) -> None:
    from pudge.manager import ManagerError
    from test_fix_batch_cleanup_keeps_unwatched_files import HASH as PACK_HASH
    from test_fix_batch_cleanup_keeps_unwatched_files import _setup as _pack_setup

    manager, client, videos = _pack_setup(tmp_path)

    def closed(_hash):
        raise RuntimeError("qBittorrent is not running")

    # qBittorrent did not answer: "could not ask" is not "not in qBittorrent", it still
    # holds the pack and would fetch the file again.
    client.lookup_torrent = closed
    with pytest.raises(ManagerError):
        manager._deselect_owned_files(PACK_HASH, None, [videos[1]])
    assert client.priorities == []
    del client.lookup_torrent  # it answers: the file is deselected
    manager._deselect_owned_files(PACK_HASH, None, [videos[1]])
    assert client.priorities == [(PACK_HASH, [0], 0)]


def _bare_manager() -> AnimeManager:
    import logging

    manager = AnimeManager.__new__(AnimeManager)
    manager.logger = logging.getLogger("rv8-retire")
    manager._torrent_admission = lambda: None
    manager.downloads_enabled = lambda: True
    manager._torrent_files_kept_on_disk = lambda *_args, **_kwargs: []
    return manager


class _IdleAria2:
    def __init__(self) -> None:
        self.running = False
        self.deleted: list[tuple[str, bool]] = []

    def idle_stopped(self) -> bool:
        return not self.running

    def known_offline(self, torrent_hash: str) -> bool:
        return torrent_hash == "feed01"

    def ensure_running(self) -> None:
        self.running = True

    def torrent_status(self, torrent_hash: str):
        if not self.running:
            raise RuntimeError("aria2 rpc not running")
        return {"hash": torrent_hash}

    def delete(self, torrent_hash: str, delete_files: bool) -> None:
        self.deleted.append((torrent_hash, delete_files))

    def stop_when_idle(self) -> None:
        self.running = False


def test_an_upgrade_removes_the_old_torrent_from_an_idle_aria2(tmp_path: Path) -> None:
    from pudge.manager import ManagerError

    manager = _bare_manager()
    aria2 = _IdleAria2()
    assert manager._retire_torrent_file([aria2], "feed01", tmp_path / "Show - 01.mkv", None) is True
    assert aria2.deleted == [("feed01", True)] and not aria2.running  # stopped again
    # Not in aria2's records: nothing to start, nothing removed.
    assert manager._retire_torrent_file([_IdleAria2()], "other", tmp_path / "Show - 01.mkv", None) is True

    class Unreachable:
        deleted: list = []

        def torrent_status(self, _hash):
            raise RuntimeError("qBittorrent did not answer")

        def delete(self, *args, **kwargs):  # never "with files" on a guess
            self.deleted.append(args)

    client = Unreachable()
    with pytest.raises(ManagerError):
        manager._retire_torrent_file([client], "feed01", tmp_path / "Show - 01.mkv", None)
    assert client.deleted == []
