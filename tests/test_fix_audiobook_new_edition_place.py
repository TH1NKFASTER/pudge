"""An audiobook whose files change (or their order: 狼と香辛料 1, whose acts were read 1, 3, 2) is a new
edition for the phone. It began at 0 there although the Mac knew the place."""

from __future__ import annotations

import wave
from pathlib import Path

import pytest

from pudge.database import Database
from test_iphone_audio_repository import checkpoint, paired


@pytest.fixture
def service(tmp_path):
    from pudge.iphone_service import IPhoneService

    return IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")


def _write(service, book: int, files: list[Path]) -> None:
    with service.db.connect() as conn:
        conn.execute("DELETE FROM audiobook_files WHERE book_id=?", (book,))
        for index, path in enumerate(files):
            conn.execute(
                "INSERT INTO audiobook_files(book_id,file_index,path,title,duration,start,end) VALUES(?,?,?,?,60,?,?)",
                (book, index, str(path), path.stem, index * 60, index * 60 + 60),
            )


@pytest.fixture
def book(service, tmp_path, monkeypatch):
    files = []
    for number in (1, 2, 3):
        path = tmp_path / f"act {number}.wav"
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1), out.setsampwidth(1), out.setframerate(100)
            out.writeframes(bytes([number]) * 6000)
        files.append(path)

    def prepared(path):
        sha = service.file_sha256(path)
        size = path.stat().st_size
        times = {"canonicalDurationMs": 60_000, "playbackDurationMs": 60_000}
        return {"sha256": sha, "originalSHA256": sha, "sizeBytes": size, "path": path, **times}

    monkeypatch.setattr(service, "_prepared_audio", prepared)
    with service.db.connect() as conn:
        book = conn.execute(
            "INSERT INTO audiobooks(path,title,duration,position,created_at,updated_at) VALUES(?,'Book',180,70,0,0)",
            (str(tmp_path),),
        ).lastrowid
    _write(service, book, [files[0], files[2], files[1]])
    return book, files


def test_a_new_edition_begins_at_the_macs_place(service, book) -> None:
    book_id, files = book
    assert service._refresh_catalog_now()["errors"] == []
    old = service.catalog()["items"][0]
    device = paired(service)[0]["deviceId"]
    revision = service.progress(old["assetId"])["revision"]
    listened = checkpoint(old, device, base=revision, position=75_000)
    listened.update(partId=old["parts"][1]["partId"], partPositionMs=15_000)
    assert service.record_checkpoint(device, listened)["status"] == "accepted"
    behind = dict(listened, checkpointId="0" * 8 + listened["checkpointId"][8:], baseProgressRevision=0)
    behind.update(deviceId="mac", playbackSessionId="another")
    assert service.record_checkpoint("mac", behind)["status"] == "conflict"

    _write(service, book_id, files)  # the order put right: the place goes with its file
    with service.db.connect() as conn:
        conn.execute("UPDATE audiobooks SET position=135 WHERE id=?", (book_id,))
    assert service._refresh_catalog_now()["errors"] == []
    new = service.catalog()["items"][0]
    assert new["assetId"] == old["assetId"] and new["editionId"] != old["editionId"]
    state = service.progress(old["assetId"])
    assert state["selected"]["editionId"] == new["editionId"]
    assert state["selected"]["positionMs"] == 135_000
    assert state["conflicts"] == []  # one of the older edition could not be chosen
    # Once: the catalog's next look changes nothing.
    service._refresh_catalog_now()
    assert service.progress(old["assetId"])["revision"] == state["revision"]


def test_a_finished_book_stays_finished_in_its_new_edition(service, book) -> None:
    book_id, files = book
    service._refresh_catalog_now()
    asset = service.catalog()["items"][0]["assetId"]
    service.mark_mac_finished(book_id, True)
    _write(service, book_id, files)
    service._refresh_catalog_now()
    state = service.progress(asset)
    assert state["finished"] and state["selected"]["editionId"] == service.manifest(asset)["editionId"]
