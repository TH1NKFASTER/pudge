"""Review round 8 (iPhone): the Mac player a handoff paused, played again on the Mac.

Continue on the phone pauses the Mac's player and marks its session handed off; its
saves are no longer the Mac's. When the person pressed play on the Mac again (the player
was still open), every save of that session was dropped, local and shared alike: an hour
listened there was lost. Playing it again takes the session back. Invented data only.
"""

from __future__ import annotations

from types import SimpleNamespace

from test_iphone_audio_repository import archived, service as service_fixture
from test_iphone_desktop_integration import desktop_book

service = service_fixture


def test_the_mac_takes_its_session_back_when_played_again(service, tmp_path):
    _device, manifest = archived(service)
    book, _path = desktop_book(service, manifest, tmp_path)
    asset, session = manifest["assetId"], "mac-session-1"
    audiobooks = getattr(service, "audiobooks", None) or SimpleNamespace()
    audiobooks._playback_sessions = {book: session}
    service.audiobooks = audiobooks
    service.begin_mac_session(asset, session)
    service.handed_off_sessions.add((asset, session))  # Continue on the phone paused it

    assert service.record_mac_position(asset, session, 30_000) is None  # the phone's now
    assert service.reclaim_mac_session(book) is True
    receipt = service.record_mac_position(asset, session, 40_000)
    assert receipt is not None and receipt["status"] == "accepted"
    assert service.reclaim_mac_session(book) is False  # nothing to take back twice


# Listening on the Mac before the iPhone service was attached (iPhone access off when Pudge
# started) was written back over by the phone's next accepted checkpoint: its older place,
# and its Finished flag. Attaching makes the Mac's newer place the shared one first.


def _book_of(service, asset: str) -> int:
    with service.db.connect() as conn:
        return int(conn.execute("SELECT book_id FROM iphone_assets WHERE id=?", (asset,)).fetchone()[0])


def test_mac_listening_before_attach_becomes_the_shared_place(service):
    from test_iphone_audio_repository import checkpoint

    device, manifest = archived(service)
    asset = manifest["assetId"]
    service.record_checkpoint(device, checkpoint(manifest, device, position=1000))
    book = _book_of(service, asset)
    assert service.reconcile_mac_places() == 0  # nothing newer on the Mac
    with service.db.connect() as conn:  # listened on the Mac with no service attached
        conn.execute("UPDATE audiobooks SET position=3.5,updated_at=? WHERE id=?", (10**10, book))
    assert service.reconcile_mac_places() == 1
    state = service.progress(asset)
    assert state["selected"]["positionMs"] == 3500 and state["selected"]["deviceId"] == "mac"
    assert service.reconcile_mac_places() == 0  # once


def test_finished_on_the_mac_before_attach_is_kept(service):
    from test_iphone_audio_repository import checkpoint

    device, manifest = archived(service)
    asset = manifest["assetId"]
    service.record_checkpoint(device, checkpoint(manifest, device, position=1000))
    book = _book_of(service, asset)
    with service.db.connect() as conn:
        conn.execute("UPDATE audiobooks SET position=0.5,finished=1,updated_at=? WHERE id=?", (10**10, book))
    assert service.reconcile_mac_places() == 1
    assert service.progress(asset)["finished"] is True
    with service.db.connect() as conn:
        assert conn.execute("SELECT finished FROM audiobooks WHERE id=?", (book,)).fetchone()[0] == 1


def test_a_failed_audio_preparation_is_logged_with_its_reason(tmp_path, monkeypatch, caplog):
    import logging
    import subprocess

    from pudge import iphone_audio
    from pudge.database import Database
    from pudge.iphone_service import IPhoneService

    service = IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")
    service.api = SimpleNamespace(logger=logging.getLogger("rv8-prepare"))
    source = tmp_path / "lib" / "broken.flac"
    source.parent.mkdir()
    source.write_bytes(b"flac" * 50)
    with service.db.connect() as conn:
        book = conn.execute(
            "INSERT INTO audiobooks(path,title,duration,created_at,updated_at) VALUES(?,?,?,0,0)",
            (str(source), "broken.flac", 1),
        ).lastrowid
        conn.execute(
            "INSERT INTO audiobook_files(book_id,file_index,path,title,duration,start,end) VALUES(?,0,?,?,1,0,1)",
            (book, str(source), "broken.flac"),
        )

    def fail(*_args, **_kwargs):
        raise subprocess.CalledProcessError(1, ["ffmpeg"], stderr=b"Invalid data found when processing input")

    monkeypatch.setattr(iphone_audio, "prepare_audio", fail)
    with caplog.at_level(logging.WARNING, logger="rv8-prepare"):
        errors = service.refresh_catalog()["errors"]
    assert [error["error"] for error in errors] == ["CalledProcessError"]
    assert "FAIL step=iphone.audio_prepare" in caplog.text
    assert "Invalid data found when processing input" in caplog.text
