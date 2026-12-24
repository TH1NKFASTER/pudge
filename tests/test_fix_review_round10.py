"""Review round 10: Jiten transport errors, audiobook playback and linking, Jimaku season
packs, rebuilds of a chosen subtitle, phone uploads, torrents and the episode review gate."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from pudge import light_novels as ln
from pudge import review_providers as rp
from pudge.archive_limits import ArchiveTooLargeError, extract_member
from pudge.audiobooks import AudiobookService
from pudge.database import Database
from pudge.light_novels import JitenMutationUnknown, JitenUnavailableError, LightNovelService

# Jiten ---------------------------------------------------------------------------------


def _mutating_service(monkeypatch, exc: Exception) -> LightNovelService:
    service = LightNovelService.__new__(LightNovelService)
    service.settings = lambda: SimpleNamespace(jiten_api_key="key")

    def fail(*_a, **_k):
        raise exc

    monkeypatch.setattr(ln.jiten_client, "request", fail)
    return service


def test_a_dropped_connection_after_a_mutation_is_unknown(monkeypatch) -> None:
    service = _mutating_service(monkeypatch, httpx.RemoteProtocolError("Server disconnected"))
    with pytest.raises(JitenMutationUnknown):
        service._jiten_mutation("srs/study-decks/1/words", {"wordId": 1})


def test_no_free_connection_means_the_mutation_was_not_sent(monkeypatch) -> None:
    service = _mutating_service(monkeypatch, httpx.PoolTimeout("no connection"))
    with pytest.raises(JitenUnavailableError):
        service._jiten_mutation("srs/study-decks/1/words", {"wordId": 1})


def test_grade_and_undo_transport_errors(monkeypatch) -> None:
    provider = rp.JitenReviewProvider("key")

    def pool(*_a, **_k):
        raise httpx.PoolTimeout("no connection")

    monkeypatch.setattr(rp.jiten_client, "request", pool)
    with pytest.raises(rp.ReviewNotSent):
        provider.submit_review(1, 0, "good", attempt_id="a1")

    def dropped(*_a, **_k):
        raise httpx.RemoteProtocolError("dropped")

    monkeypatch.setattr(rp.jiten_client, "request", dropped)
    with pytest.raises(rp.ReviewProviderError):
        provider.undo_review(1, 0)


def test_deck_ids_of_a_stale_entry_are_not_kept_as_fresh(monkeypatch) -> None:
    service = LightNovelService.__new__(LightNovelService)
    service.settings = lambda: SimpleNamespace(jiten_api_key="key")
    service._jiten_live_state_cache = {}
    service._jiten_live_state_lock = ln.threading.Lock()
    service._invalidated_since = lambda *_a: False
    service._jiten_live_state_key = lambda word, reading: ("acct", word, reading)
    stale = {"studyDeckIds": [], "states": ["new"]}
    service._cached_jiten_live_state = lambda *_a, allow_stale=False: dict(stale) if allow_stale else None
    service._jiten_get = lambda _path: ["new"]
    payload = service.jiten_live_state(5, 0)
    assert payload["normalizedState"] == "not_in_deck"
    _at, kept = service._jiten_live_state_cache[("acct", 5, 0)]
    assert "studyDeckIds" not in kept
    assert kept["normalizedState"] == "new"


# Audiobooks ------------------------------------------------------------------------------


def _audiobooks(tmp_path: Path) -> AudiobookService:
    service = AudiobookService(
        Database(tmp_path / "db.sqlite3"), ffprobe="ffprobe", mpv="mpv", cache_dir=tmp_path / "cache"
    )
    service.prepare_transcription = lambda *a, **k: {"status": "queued"}
    service.prepare_alignment = lambda *a, **k: {"status": "queued"}
    return service


def _chaptered_book(service: AudiobookService, folder: Path) -> int:
    now = time.time()
    folder.mkdir(parents=True, exist_ok=True)
    with service.db.connect() as conn:
        book_id = conn.execute(
            "INSERT INTO audiobooks(path,title,duration,position,finished,created_at,updated_at) "
            "VALUES(?,?,5400,0,0,?,?)",
            (str(folder), "b", now, now),
        ).lastrowid
        for index in range(3):
            path = folder / f"{index}.mp3"
            path.write_bytes(b"audio")
            conn.execute(
                "INSERT INTO audiobook_files(book_id,file_index,path,title,duration,start,end) "
                "VALUES(?,?,?,?,?,?,?)",
                (book_id, index, str(path), str(index), 1800, index * 1800, (index + 1) * 1800),
            )
            conn.execute(
                "INSERT INTO audiobook_chapters(book_id,chapter_index,title,start,end) VALUES(?,?,?,?,?)",
                (book_id, index, f"c{index}", index * 1800, (index + 1) * 1800),
            )
    return int(book_id)


def test_a_chapter_file_started_at_zero_is_not_sent_to_the_book_time(tmp_path: Path) -> None:
    service = _audiobooks(tmp_path)
    book_id = _chaptered_book(service, tmp_path / "book")
    sent: list[list] = []
    service._ipc_command = lambda _path, command: sent.append(command) or {"error": "success", "data": 0}
    service._ipc_get = lambda _path, prop: 2 if prop == "playlist-pos" else False
    service._startup_targets[book_id] = {
        "global_position": 3600.0,
        "local_position": 0.0,
        "file_index": 2,
        "speed": 2.0,
        "launched_at": time.monotonic() - 1.5,
    }
    service._reconcile_startup_position(book_id, Path("/x.sock"), 3600.0)
    seeks = [command for command in sent if command and command[0] == "seek"]
    assert all(command[1] < 1800 for command in seeks), seeks


def test_end_of_chapter_sleep_follows_a_seek_into_the_next_chapter(tmp_path: Path) -> None:
    service = _audiobooks(tmp_path)
    book_id = _chaptered_book(service, tmp_path / "book")
    service.is_playing = lambda _id: True
    service._ipc_paths[book_id] = Path("/x.sock")
    service._ipc_get = lambda _path, prop: 1 if prop == "playlist-pos" else False
    service._ipc_command = lambda _path, _command: {"error": "success"}
    service._sleep_chapter_ends[book_id] = 1800.0
    service.seek_to(book_id, 1800.0)
    assert service._sleep_chapter_ends[book_id] == 3600.0


def test_resume_refuses_missing_files_and_starts_a_finished_book_over(tmp_path: Path, monkeypatch) -> None:
    service = _audiobooks(tmp_path)
    book_id = _chaptered_book(service, tmp_path / "book")
    (tmp_path / "book" / "1.mp3").unlink()
    with pytest.raises(FileNotFoundError):
        service.play(book_id)
    (tmp_path / "book" / "1.mp3").write_bytes(b"audio")
    with service.db.connect() as conn:
        conn.execute("UPDATE audiobooks SET finished=1, position=5400 WHERE id=?", (book_id,))
    started: list[list[str]] = []

    def popen(command, *_a, **_k):
        started.append(list(command))
        raise FileNotFoundError("mpv")

    monkeypatch.setattr("pudge.audiobooks.subprocess.Popen", popen)
    with pytest.raises(RuntimeError):
        service.play(book_id)
    assert started, "mpv was not started"
    assert any(part == "--playlist-start=0" for part in started[0]), started[0]
    assert not any(
        part.startswith("--start=") and part != "--start=0" and part != "--start=0.000" for part in started[0]
    ), started[0]


def test_a_probe_finishing_after_a_delete_does_not_bring_the_book_back(tmp_path: Path) -> None:
    service = _audiobooks(tmp_path)
    service.auto_link_audiobook = lambda *a, **k: None
    path = tmp_path / "icloud.m4b"
    path.write_bytes(b"x")

    def probe(_path, timeout=30.0):
        if timeout <= 3.0:
            raise subprocess.TimeoutExpired("ffprobe", timeout)
        return 3600.0, []

    service._probe = probe
    queued: list[tuple] = []
    service._queue_metadata_refresh = lambda book_id, path, **_k: queued.append((book_id, path))
    book = service.import_file(path)
    service.delete(book["id"])
    service._metadata_refresh_worker(*queued[0])
    with service.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM audiobooks").fetchone()[0] == 0


def test_volume_folders_of_a_series_are_separate_books(tmp_path: Path) -> None:
    service = _audiobooks(tmp_path)
    parent = tmp_path / "Series"
    for name in ("Vol 1 - Start", "Vol 2 - Next"):
        (parent / name).mkdir(parents=True)
        (parent / name / "01.mp3").write_bytes(b"audio")
    assert service.folder_import_targets(parent) == [
        (parent / "Vol 1 - Start").resolve(),
        (parent / "Vol 2 - Next").resolve(),
    ]


def test_linking_one_novel_never_relinks_another_pair(tmp_path: Path) -> None:
    service = _audiobooks(tmp_path)
    now = time.time()
    with service.db.connect() as conn:
        conn.executescript(
            "CREATE TABLE IF NOT EXISTS ln_books (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,"
            " file_path TEXT NOT NULL UNIQUE, file_type TEXT NOT NULL DEFAULT 'epub', volume INTEGER,"
            " anilist_id INTEGER, cover_url TEXT NOT NULL DEFAULT '', finished INTEGER NOT NULL DEFAULT 0,"
            " created_at REAL NOT NULL, updated_at REAL NOT NULL);"
            "CREATE TABLE IF NOT EXISTS ln_chapters (id INTEGER PRIMARY KEY AUTOINCREMENT, book_id INTEGER NOT NULL,"
            " chapter_index INTEGER NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL, text_hash TEXT NOT NULL);"
        )
        wolf = conn.execute(
            "INSERT INTO ln_books(title,file_path,volume,created_at,updated_at) VALUES(?,?,?,?,?)",
            ("狼と香辛料", "/x/wolf1.epub", 1, now, now),
        ).lastrowid
        other = conn.execute(
            "INSERT INTO ln_books(title,file_path,volume,created_at,updated_at) VALUES(?,?,?,?,?)",
            ("全然別の本", "/x/other3.epub", 3, now, now),
        ).lastrowid
        audio = conn.execute(
            "INSERT INTO audiobooks(path,title,duration,position,finished,created_at,updated_at)"
            " VALUES(?,?,100,0,0,?,?)",
            ("/a/wolf1.m4b", "狼と香辛料 1", now, now),
        ).lastrowid
    assert service.auto_link_audiobook(audio)["ln_book_id"] == wolf
    service.unlink_light_novel(wolf)
    assert service.auto_link_light_novel(other) is None
    with service.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM reading_audio_links").fetchone()[0] == 0
    service.db.set_state(f"ln_audiobook_user_detached:{wolf}", "1")
    assert service.auto_link_audiobook(audio) is None


# Jimaku archives ---------------------------------------------------------------------------


def test_a_7z_season_pack_serves_every_episode(tmp_path: Path, monkeypatch) -> None:
    from pudge.models import JimakuFile, VideoIdentity
    from pudge.providers.jimaku import materialize_jimaku_files

    archive = tmp_path / "Show.S01.1080p.7z"
    archive.write_bytes(b"fake")
    tool = tmp_path / "7zz"
    line = "こんにちは、今日はいい天気ですね。私は学生です。ありがとうございます。それでは行きましょう。"
    tool.write_text(
        "#!/bin/sh\n"
        'for arg in "$@"; do case "$arg" in -o*) out=${arg#-o} ;; esac; done\n'
        "for n in 01 02 03; do printf '1\\n00:00:01,000 --> 00:00:02,000\\n"
        + line
        + '\\n\\n\' > "$out/Show - $n.ja.srt"; done\n',
        encoding="utf-8",
    )
    tool.chmod(0o755)
    monkeypatch.setenv("PUDGE_7ZIP", str(tool))
    monkeypatch.setenv("PUDGE_BSDTAR", "/nonexistent")

    class Client:
        def download(self, _item, _cache_dir):
            return archive

    item = JimakuFile(
        url="https://example.test/" + archive.name, name=archive.name, size=1, last_modified="", score=70.0
    )
    found = {}
    for episode in (1, 2, 3):
        candidates = materialize_jimaku_files(
            Client(),  # type: ignore[arg-type]
            item,
            VideoIdentity(title="Show", episode=episode),
            tmp_path / f"Show - {episode:02d}.mkv",
            tmp_path / "cache",
        )
        found[episode] = [candidate.path.name for candidate in candidates]
    assert all(len(names) == 1 for names in found.values()), found
    assert "Show - 02.ja.srt" in found[2][0] and "Show - 03.ja.srt" in found[3][0]


def test_long_japanese_names_fit_and_vobsub_pairs_share_a_prefix(tmp_path: Path) -> None:
    from pudge.providers import jimaku

    name = jimaku._safe_name("長い名前" * 40 + ".ja.srt")
    assert len(name.encode("utf-8")) <= 200 and name.endswith(".srt")
    archive = tmp_path / "pack.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("Show - 01.idx", "# VobSub index file, v7\n")
        zf.writestr("Show - 01.sub", b"\x00" * 64)
    from pudge.models import VideoIdentity

    out = tmp_path / "out"
    out.mkdir()
    jimaku._extract_archive_all(
        archive, VideoIdentity(title="Show", episode=1), tmp_path / "Show - 01.mkv", out, False
    )
    prefixes = {path.name.split("_", 1)[0] for path in out.iterdir() if not path.name.startswith(".")}
    assert len(prefixes) == 1, sorted(path.name for path in out.iterdir())


def test_an_archive_member_is_written_whole_or_not_at_all(tmp_path: Path) -> None:
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("big.srt", "x" * 5000)
    target = tmp_path / "big.srt"
    with zipfile.ZipFile(archive) as zf, pytest.raises(ArchiveTooLargeError):
        extract_member(zf, "big.srt", target, limit=100)
    assert not target.exists()
    assert not [path for path in tmp_path.iterdir() if path.name.endswith(".part")]
    with zipfile.ZipFile(archive) as zf:
        extract_member(zf, "big.srt", target, limit=10_000)
    assert target.read_text() == "x" * 5000


# Rebuild rules -----------------------------------------------------------------------------


def test_rebuild_rules_leave_a_chosen_subtitle_alone(tmp_path: Path, monkeypatch) -> None:
    sys.path.insert(0, str(Path(__file__).parent))
    from t71g08_support import subtitle_library
    from test_fix_subtitle_rebuild_rules import SAMPLES, _select

    for method in sorted(SAMPLES):
        folder = tmp_path / method
        folder.mkdir()
        manager, video, _calls = subtitle_library(folder, monkeypatch)
        _source, alignment = SAMPLES[method]
        _select(manager, video, alignment, source="manual")
        assert getattr(manager, method)() == 0, method


def _phone_service(tmp_path: Path):
    from pudge.iphone_service import IPhoneService

    return IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")


# Phone uploads ------------------------------------------------------------------------------


def test_an_upload_still_receiving_chunks_is_not_cleaned_up(tmp_path: Path) -> None:
    service = _phone_service(tmp_path)
    service.LIBRARY_IMPORT_STALE_SECONDS = 60
    folder = service.root / "staging" / "import-0f0e1d2c-0000-4000-8000-000000000000"
    folder.mkdir(parents=True)
    (folder / "upload").write_bytes(b"chunk")
    old = time.time() - 3600
    os.utime(folder, (old, old))
    service._drop_stale_library_imports()
    assert folder.exists()
    os.utime(folder / "upload", (old, old))
    os.utime(folder, (old, old))
    service._drop_stale_library_imports()
    assert not folder.exists()


def test_an_archive_too_large_for_the_free_space_is_refused(tmp_path: Path, monkeypatch) -> None:
    service = _phone_service(tmp_path)
    from test_iphone_audio_repository import audio_manifest, paired

    from pudge import iphone_service

    request, _ = paired(service)
    monkeypatch.setattr(iphone_service.shutil, "disk_usage", lambda _path: SimpleNamespace(free=1024))
    with pytest.raises(ValueError, match="free space"):
        service.begin_archive(request["deviceId"], audio_manifest(b"audio"))


def test_a_type_error_on_the_mac_is_not_a_conflict_for_the_phone(tmp_path: Path) -> None:
    import http.client
    import json
    import ssl

    from test_fix_iphone_checkpoint_device_change import _token

    from pudge.iphone_http import start_iphone_server
    from pudge.iphone_service import IPhoneService

    service = IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")
    token = _token(service)

    def broken(*_a, **_k):
        raise TypeError("a bug on the Mac")

    service.record_checkpoint = broken
    server, thread, _pin = start_iphone_server(service, host="127.0.0.1", port=0)
    try:
        context = ssl.create_default_context(cafile=str(service.root / "tls-cert.pem"))
        context.check_hostname = False
        connection = http.client.HTTPSConnection("127.0.0.1", server.server_port, context=context, timeout=10)
        connection.request(
            "POST",
            "/api/v2/checkpoints",
            json.dumps({"eventId": "x"}),
            {"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        response.read()
        connection.close()
        assert response.status == 500
    finally:
        server.shutdown()
        server.wait_for_requests(timeout=5)
        server.server_close()
        thread.join(5)


# Torrents -----------------------------------------------------------------------------------


def test_reordering_downloads_does_nothing_with_torrents_off() -> None:
    from pudge.manager import AnimeManager

    manager = AnimeManager.__new__(AnimeManager)
    manager.downloads_enabled = lambda: False

    class Db:
        def downloads(self):
            raise AssertionError("not read with torrents off")

    manager.db = Db()
    assert manager.prioritize_nearest_episodes() == 0


def test_a_failed_aria2_download_is_added_again(tmp_path: Path) -> None:
    from pudge.providers.aria2 import Aria2Client

    client = Aria2Client.__new__(Aria2Client)
    calls: list[tuple] = []
    info_hash = "a" * 40
    client._run_hook = lambda: None
    client.state_dir = tmp_path
    client.ensure_running = lambda: None
    client._load_metadata = lambda: {"gid1": {"info_hash": info_hash}}

    def rpc(method, params):
        calls.append((method, params))
        if method == "aria2.tellStatus":
            return {"gid": "gid1", "status": "error"}
        return "OK"

    client._rpc_raw = rpc

    class Added(Exception):
        pass

    def add_source(*_a, **_k):
        raise Added()

    client._safe_gid = lambda *_a: "gid1"
    client._torrent_payload = lambda _url: b""
    client._add_source = add_source
    client.paused_on_add = False
    client._seed_options = dict
    release = SimpleNamespace(
        info_hash=info_hash, magnet="magnet:?xt=urn:btih:" + info_hash, torrent_url="", title="t", score=1.0
    )
    with pytest.raises(Added):
        client.add_release(release, save_path=tmp_path, category="c", tags=[])  # type: ignore[arg-type]
    assert ("aria2.removeDownloadResult", ["gid1"]) in calls


# Episode review gate ----------------------------------------------------------------------------


def test_a_due_card_jiten_refuses_no_longer_holds_the_gate(tmp_path: Path, monkeypatch) -> None:
    from test_review_gate_episode_due import _FakeDb, _FakeLightNovels

    import pudge.web_app as web_app_module
    from pudge.light_novels import LightNovelError
    from pudge.web_app import WebAppApi

    video = tmp_path / "ep.mkv"
    subtitle = tmp_path / "ep.srt"
    video.write_bytes(b"v")
    subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\n猫。\n", encoding="utf-8")
    api = WebAppApi.__new__(WebAppApi)
    api.config = SimpleNamespace(
        ui=SimpleNamespace(
            review_gate_enabled=True, review_gate_count=1, review_gate_all_due_episode_words=True
        ),
        paths=SimpleNamespace(cache_dir=tmp_path / "cache"),
        tools=SimpleNamespace(ffmpeg="ffmpeg", ffprobe="ffprobe"),
    )
    api.manager = SimpleNamespace(db=_FakeDb(video, subtitle))
    api.light_novels = _FakeLightNovels()
    api.logger = SimpleNamespace(info=lambda *a, **k: None, warning=lambda *a, **k: None)
    monkeypatch.setattr(
        web_app_module,
        "build_episode_due_review_cards",
        lambda *a, **k: {
            "cards": [
                {"wordId": 1, "readingIndex": 0, "pudgeCardKey": "1:0"},
                {"wordId": 2, "readingIndex": 0, "pudgeCardKey": "2:0"},
            ],
            "episode_pairs": 2,
            "due_pairs": 2,
        },
    )
    graded = api.light_novels.strict_review_submit

    def submit(word_id, reading_index, grade, **kwargs):
        if word_id == 2:
            raise LightNovelError("This Jiten card has no review history")
        return graded(word_id, reading_index, grade, **kwargs)

    api.light_novels.strict_review_submit = submit
    api.review_gate_begin(str(video))
    api.review_gate_review(str(video), 1, 0, "good", "a1")
    with pytest.raises(LightNovelError):
        api.review_gate_review(str(video), 2, 0, "good", "b1")
    again = api.review_gate_begin(str(video))
    assert again["granted"] is True
    assert [card["pudgeCardKey"] for card in again["cards"]] == []


# Focus after a video ------------------------------------------------------------------------------


def _focus_with_gesture(gesture: dict[str, float]):
    from test_fix_app_stays_in_front_after_video import MPV, PUDGE
    from test_fix_cmd_tab_brings_the_video_back import Clock

    from pudge.player_focus import PlayerFocus

    clock, brought = Clock(), []
    focus = PlayerFocus(
        own_pid=PUDGE,
        root_pid=10,
        bring=lambda pid: brought.append(pid) or True,
        input_ages=lambda: (30.0, 30.0),
        press_age=lambda: 30.0,
        is_descendant=lambda pid, root: pid == MPV and root == 10,
        log=lambda _line: None,
        clock=clock,
        gesture_age=lambda: gesture["age"],
    )
    focus.activated(PUDGE, "pudge")
    focus.activated(MPV, "mpv")
    focus.terminated(MPV)
    clock.now += 0.6
    return focus, brought


def test_a_scroll_before_the_close_is_not_a_switch_but_a_swipe_after_it_is() -> None:
    from test_fix_app_stays_in_front_after_video import PUDGE, STEAM

    gesture = {"age": 0.6 + 0.5}  # scrolling (momentum) up to half a second before the close
    focus, brought = _focus_with_gesture(gesture)
    assert focus.activated(STEAM, "steam_osx") is True and brought == [PUDGE]

    gesture = {"age": 0.1}  # a swipe to another Space after the close
    focus, brought = _focus_with_gesture(gesture)
    assert focus.activated(STEAM, "steam_osx") is False and brought == []


def test_a_title_handed_over_never_puts_the_last_anchor_past_the_chapter_end() -> None:
    from pudge.read_along import hand_over_titles

    before = {"anchors": [[0, 0], [1000, 5], [3000, 5]], "startMs": 0, "endMs": 3000}
    after = {"anchors": [[4000, 0], [4400, 8], [9000, 60]], "startMs": 4000, "endMs": 9000}
    hand_over_titles([before, after])
    assert all(moment <= before["endMs"] for moment, _offset in before["anchors"])
    assert after["anchors"][0][0] <= 4000
