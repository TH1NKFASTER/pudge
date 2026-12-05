"""Review round 8 (app runtime): the app's own loops after a quiesce, and the review gate
when Jiten is down.

* A refused update (or a restore) quiesces every task, and resume() only lets new ones in:
  daily library copies, reading/listening time, schedule notices, background manga OCR and
  the memory report never ran again until the next launch. They start again now.
* The review gate (one card per episode, the default) let the episode through when Jiten had
  no card to give, but an error fetching cards (Jiten down, refused) reached the page and
  every play asked again: no episode played until Jiten was back. It plays now.
Invented data only.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from pudge.light_novels import LightNovelError
from pudge.task_supervisor import TaskSupervisor
from pudge.web_app import WebAppApi


def test_a_refused_update_starts_the_app_loops_again() -> None:
    api = WebAppApi.__new__(WebAppApi)
    api.task_supervisor = TaskSupervisor()
    api._stop_scheduled_agent = lambda: None
    api._start_scheduled_agent = lambda: None
    api._restore_background_blockers = lambda: []
    api.logger = logging.getLogger("rv8-loops")
    runs: list[float] = []
    started = threading.Event()

    def loop(cancel_event: threading.Event) -> None:
        runs.append(time.monotonic())
        started.set()
        cancel_event.wait(30.0)

    api._consumption_runtime_loop = loop
    api.task_supervisor.start(name="consumption-runtime-recorder", target=loop, pass_cancel_event=True)
    assert started.wait(2.0)
    api._quiesce_manga_ocr = lambda timeout: ["manga-ocr"]  # the preflight refuses the update
    try:
        with pytest.raises(RuntimeError):
            api._prepare_update_shutdown()
        deadline = time.monotonic() + 2.0
        while len(runs) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(runs) == 2
        running = [
            row for row in api.task_supervisor.status() if row["running"] and not row["cancel_requested"]
        ]
        assert [row["name"] for row in running] == ["consumption-runtime-recorder"]
        # A loop this app never started (safe mode) is not started by a resume either.
        assert "memory-report" not in {row["name"] for row in api.task_supervisor.status()}
    finally:
        api.task_supervisor.shutdown(timeout=2.0)


def test_the_default_gate_lets_the_episode_play_when_jiten_is_down(tmp_path: Path, caplog) -> None:
    from test_review_gate_episode_due import _FakeDb, _FakeLightNovels

    video, subtitle = tmp_path / "ep.mkv", tmp_path / "ep.srt"
    video.write_bytes(b"video")
    subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\n猫。\n", encoding="utf-8")
    api = WebAppApi.__new__(WebAppApi)
    api.config = SimpleNamespace(
        ui=SimpleNamespace(
            review_gate_enabled=True, review_gate_count=5, review_gate_all_due_episode_words=False
        ),
        paths=SimpleNamespace(cache_dir=tmp_path / "cache"),
        tools=SimpleNamespace(ffmpeg="ffmpeg", ffprobe="ffprobe"),
    )
    api.manager = SimpleNamespace(db=_FakeDb(video, subtitle))

    class JitenDown(_FakeLightNovels):
        def strict_review_candidates(self, **_kwargs):
            raise LightNovelError("Jiten is not answering")

    api.light_novels = JitenDown()
    api.logger = logging.getLogger("rv8-gate")
    api._review_gate_count_ready_anime = lambda: 1

    with caplog.at_level(logging.WARNING, logger="rv8-gate"):
        result = api.review_gate_begin(str(video))

    assert (result["blocking"], result["granted"], result["reason"]) == (False, False, "review_unavailable")
    assert result["cards"] == [] and "Jiten is not answering" in result["message"]
    assert "reason=review_unavailable" in caplog.text
    assert api._play_key(str(video)) in api._review_gate_unavailable  # the next play goes through


def test_audiobook_recovery_waits_for_every_selected_track(tmp_path: Path) -> None:
    import os

    from test_fix_fable3_review_leftovers import _api as _recovery_api

    api, _asked = _recovery_api(1.0)
    destination = tmp_path / "Volume 02"
    tracks = [destination / "release-root" / f"audio-{n:04d}.m4b" for n in range(1, 6)]
    tracks[0].parent.mkdir(parents=True)
    book = {"id": 9, "title": "Sample Volume II", "series_title": "Sample Volume", "volume": 2}
    api._write_ln_audiobook_selection_manifest(
        destination,
        book=book,
        torrent_hash="feedface",
        selected=[{"name": f"release-root/{track.name}", "size_bytes": 64} for track in tracks],
        collection=False,
    )
    stamp = time.time() - 600
    for track in tracks[:2]:  # Pudge quit mid-download: 2 of 5 tracks are there
        track.write_bytes(b"\0" * 64)
        os.utime(track, (stamp, stamp))
    assert api._recoverable_light_novel_audiobook_paths(book, destination) == []


def test_a_folder_setting_written_as_a_string_is_not_split_into_letters(tmp_path: Path) -> None:
    from pudge.config import CONFIG_WARNINGS, load_config

    config_path = tmp_path / "config.toml"
    config_path.write_text(
        '[paths]\nwatched_media_dirs = "~/Downloads"\nsubtitle_dirs = "/"\n', encoding="utf-8"
    )
    CONFIG_WARNINGS.clear()
    config = load_config(config_path, resolve_secrets=False, apply_language=False)
    assert config.paths.download_dirs == []
    assert config.paths.subtitle_dirs == []
    assert any("watched_media_dirs" in warning for warning in CONFIG_WARNINGS)


def test_no_library_is_created_on_a_disk_that_is_not_connected() -> None:
    from pudge.database import Database, LibraryDiskAbsent

    path = Path("/Volumes/PudgeRv8NoSuchDisk/pudge/library.sqlite3")
    with pytest.raises(LibraryDiskAbsent) as absent:
        Database(path)
    assert absent.value.path == path
    assert not path.parent.exists()


def test_the_launch_asks_to_connect_the_library_disk(tmp_path: Path, monkeypatch) -> None:
    import inspect

    from pudge import web_app

    source = inspect.getsource(web_app.launch_web_app)
    assert "except LibraryDiskAbsent as absent:" in source
    assert 't("web.libraryDiskAbsentRetry")' in source


def test_a_volume_view_on_a_disk_without_hard_links_uses_symbolic_links(tmp_path: Path, monkeypatch) -> None:
    import errno
    import os

    destination = tmp_path / "Collection"
    # One folder with every volume's tracks: the selected ones get a view of their own.
    tracks = [destination / "release-root" / f"Volume 02 - {n:02d}.m4b" for n in (1, 2)]
    other = destination / "release-root" / "Volume 03 - 01.m4b"
    for path in (*tracks, other):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\0" * 16)
    imported: list[list[Path]] = []

    class Audiobooks:
        fail = False

        def import_folder(self, root, **_kwargs):
            files = sorted(Path(root).iterdir())
            imported.append(files)
            if self.fail:
                raise RuntimeError("import failed")
            return {"id": 1}

    def no_hard_links(*_args, **_kwargs):
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr(os, "link", no_hard_links)
    api = WebAppApi.__new__(WebAppApi)
    api.audiobooks = Audiobooks()
    book = {"id": 9, "title": "Sample Volume II", "volume": 2}
    assert api._import_recovered_light_novel_audiobook(book, destination, tracks) == {"id": 1}
    assert [path.is_symlink() for path in imported[0]] == [True, True]
    assert [path.resolve() for path in imported[0]] == [track.resolve() for track in tracks]
    api.audiobooks.fail = True
    views = destination / ".pudge-volume-import"
    before = set(views.iterdir())
    with pytest.raises(RuntimeError):
        api._import_recovered_light_novel_audiobook(book, destination, tracks)
    assert set(views.iterdir()) == before  # the failed attempt's view is gone


def test_no_irodori_generation_starts_while_irodori_is_updated() -> None:
    api = WebAppApi.__new__(WebAppApi)
    api._audiobook_generation_runtime = lambda values=None: {"provider": "irodori"}
    api.audiobooks = SimpleNamespace(link_for_light_novel=lambda *_a, **_k: None)
    api._audiobook_link_kind = lambda *_a, **_k: "none"
    api._irodori_tts_lock = threading.Lock()
    api._irodori_tts_threads = {}
    release = threading.Event()
    api._irodori_install_thread = threading.Thread(target=release.wait, daemon=True)
    api._irodori_install_thread.start()
    try:
        with pytest.raises(LightNovelError):
            api._start_light_novel_tts(5, mode="generate")
    finally:
        release.set()
        api._irodori_install_thread.join(2.0)
    assert api._irodori_install_running() is False


def test_two_generations_keep_one_voice_per_character(tmp_path: Path) -> None:
    path = tmp_path / "characters" / "profiles.json"
    first = {7: {"name": "Hero", "caption": "first voice"}}
    second = {7: {"name": "Hero", "caption": "second voice"}, 8: {"name": "Rival", "caption": "rival voice"}}
    # Both read an empty file; the first one wrote, then the second.
    WebAppApi._write_audiobook_character_profiles(path, first, prefer_stored=True)
    WebAppApi._write_audiobook_character_profiles(path, second, prefer_stored=True)
    stored = WebAppApi._read_audiobook_character_profiles(path)
    assert stored[7]["caption"] == "first voice" and stored[8]["caption"] == "rival voice"
    assert second[7]["caption"] == "first voice"  # the second book is voiced with it too
    # An imported markup is the user's choice: it wins, and nobody else's voice is dropped.
    WebAppApi._write_audiobook_character_profiles(path, {7: {"name": "Hero", "caption": "chosen"}})
    stored = WebAppApi._read_audiobook_character_profiles(path)
    assert stored[7]["caption"] == "chosen" and stored[8]["caption"] == "rival voice"


def test_a_toggle_that_could_not_be_saved_leaves_nothing_pending(tmp_path: Path, monkeypatch) -> None:
    from pudge import web_app
    from test_v0728_torrent_global_off_admission import _api

    def unwritable(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(web_app, "write_torrents_enabled", unwritable)
    monkeypatch.setattr(web_app, "write_config", unwritable)
    api = _api(tmp_path, [], enabled=False)
    with pytest.raises(OSError):
        api.set_torrents_enabled(True)
    assert api._torrent_session_enabled is False  # rolled back
    assert api._torrent_ui_version_pending is False  # the Home snapshot is kept again
