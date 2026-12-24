"""Removing a finished download from Downloads works while aria2 is stopped, with its files too.

aria2 stops itself after ten idle minutes and forgets finished downloads then. "Remove" answered
that aria2 does not run (all nine downloads listed on the user's Mac were finished ones), and with
aria2 running again "Remove files" took the episode from the library but left its file on disk.
Invented data only.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from test_fix_tails_review_leftovers import _saved_torrent
from test_web_app import make_api

from pudge.manager_models import DownloadItem, LibraryAnime, LibraryEpisode
from pudge.providers.aria2 import Aria2Client, Aria2Error

HASH = "ab" * 20


@pytest.fixture
def finished(tmp_path: Path, monkeypatch):
    """A finished single-episode download with its library row, unknown to aria2 by now."""
    api = make_api(tmp_path)
    manager = api.manager
    manager.config.aria2.enabled, manager.config.qbittorrent.enabled = True, False
    folder = tmp_path / "library" / "Invented"
    video = folder / "Invented - 05.mkv"
    _saved_torrent(folder, HASH, video.name, 4)
    video.write_bytes(b"done")
    client = Aria2Client(state_dir=tmp_path / "aria2", auto_start=False)
    with client._metadata_transaction() as current:
        current[HASH[:16]] = {
            "info_hash": HASH,
            "title": video.name,
            "save_path": str(folder),
            "media_id": 5,
            "episode": 5,
            "added_on": int(time.time()) - 7200,
            "completed_on": int(time.time()) - 7000,
        }
    running: list[str] = []

    def rpc(method, _params=None):
        if not running:
            raise Aria2Error("aria2 RPC is not running")
        if method in {"aria2.tellActive", "aria2.tellWaiting", "aria2.tellStopped"}:
            return []
        if method == "aria2.saveSession":
            return "OK"
        raise Aria2Error(f"aria2 RPC: GID {HASH[:16]} is not found")

    monkeypatch.setattr(client, "_probe", lambda: bool(running))
    monkeypatch.setattr(client, "_rpc_raw", rpc)
    client.mark_deliberately_stopped()
    monkeypatch.setattr(manager, "torrent_clients", lambda: [("aria2", client)])
    db = manager.db
    db.upsert_anime(LibraryAnime(media_id=5, title="Invented", status="CURRENT", episodes=12))
    db.upsert_episode(LibraryEpisode(5, "Invented", 5, video, state="ready", torrent_hash=HASH))
    raw = {"backend": "aria2", "_backends": ["aria2"]}
    db.upsert_download(
        DownloadItem(HASH, video.name, "complete", 1.0, str(folder), str(video), 5, 5, raw=raw)
    )
    return api, client, video, running


@pytest.mark.parametrize("aria2_runs", [False, True])
def test_remove_with_files_deletes_the_file_and_its_rows(finished, aria2_runs: bool) -> None:
    api, client, video, running = finished
    running.extend(["yes"] * aria2_runs)
    api.torrent_download_action(HASH, "remove", delete_files=True, backend="aria2")
    assert not video.exists() and api.manager.db.episode_by_path(video) is None
    assert api.manager.db.downloads() == [] and client._load_metadata() == {}
    assert not video.parent.exists()  # with the saved .torrent, nothing else was in it


@pytest.mark.parametrize("aria2_runs", [False, True])
def test_remove_keeps_the_file_and_its_episode(finished, aria2_runs: bool) -> None:
    api, client, video, running = finished
    running.extend(["yes"] * aria2_runs)
    api.torrent_download_action(HASH, "remove", backend="aria2")
    row = api.manager.db.episode_by_path(video)
    assert video.is_file() and row is not None and row.state == "ready"
    assert api.manager.db.downloads() == []
    # Nothing brings it back to the list.
    assert client.completed_on_disk() == []


def test_a_file_outside_the_library_is_never_deleted(finished, tmp_path: Path) -> None:
    api, _client, video, _running = finished
    other = tmp_path / "elsewhere" / "Invented - 06.mkv"
    other.parent.mkdir()
    other.write_bytes(b"mine")
    api.manager.db.upsert_episode(LibraryEpisode(5, "Invented", 6, other, state="ready", torrent_hash=HASH))
    api.torrent_download_action(HASH, "remove", delete_files=True, backend="aria2")
    assert not video.exists() and other.read_bytes() == b"mine"
