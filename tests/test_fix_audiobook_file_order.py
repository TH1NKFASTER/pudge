"""The files of an audiobook in the order they are read, and what moves with them."""

from __future__ import annotations

import unicodedata
from pathlib import Path

from pudge.audiobooks import AudiobookService, audio_file_order
from pudge.database import Database

ACTS = [
    "あとがき",
    "序幕",
    "第一幕・1",
    "第一幕・2",
    "第一幕・10",
    "第三幕・1",
    "第二幕・1",
    "第四幕・1",
    "終幕",
    "タイトル",
]
HEARD = [
    "タイトル",
    "序幕",
    "第一幕・1",
    "第一幕・2",
    "第一幕・10",
    "第二幕・1",
    "第三幕・1",
    "第四幕・1",
    "終幕",
    "あとがき",
]


def _ordered(names: list[str], tracks: list | None = None) -> list[str]:
    order = audio_file_order([f"{name}.m4a" for name in names], tracks or [None] * len(names))
    return [names[index] for index in order]


def test_parts_named_with_kanji_numbers_go_by_the_number() -> None:
    assert _ordered(sorted(ACTS)) == HEARD
    assert _ordered(["下巻", "中巻", "上巻"]) == ["上巻", "中巻", "下巻"]
    assert _ordered(["後編", "前編"]) == ["前編", "後編"]
    titled = ["書名 プロローグ", "書名 第一章", "書名 第二章", "書名 第三章", "書名 エピローグ"]
    assert _ordered(sorted(titled)) == titled
    chapters = [f"第{number}章 名前" for number in ("一", "二", "九", "十", "十一", "二十", "二十一", "百")]
    assert _ordered(sorted(chapters)) == chapters


def test_track_numbers_decide_only_where_the_names_do_not() -> None:
    names = sorted(ACTS)
    tracks = [(1, HEARD.index(name) + 1) for name in names]
    assert _ordered(names, tracks) == HEARD
    # Two discs without a disc number: the same track twice proves nothing.
    assert _ordered(names, [(1, 1)] * len(names)) == HEARD
    # Numbered names go by their numbers, whatever a ripper wrote into the files.
    assert _ordered(["Book 10", "Book 2", "Book 1"], [(1, 1), (1, 2), (1, 3)]) == [
        "Book 1",
        "Book 2",
        "Book 10",
    ]
    discs = ["Disc 2/01", "Disc 1/02", "Disc 1/01"]
    assert _ordered(discs) == ["Disc 1/01", "Disc 1/02", "Disc 2/01"]


def _service(tmp_path: Path) -> AudiobookService:
    service = AudiobookService(
        Database(tmp_path / "library.sqlite3"), ffprobe="ffprobe", mpv="mpv", cache_dir=tmp_path / "cache"
    )
    service._probe = lambda path, **_kwargs: (100.0, [])  # type: ignore[method-assign]
    return service


def _folder(tmp_path: Path, name: str = "book") -> Path:
    folder = tmp_path / name
    folder.mkdir()
    for part in ("第一幕", "第二幕", "第三幕"):
        (folder / f"{part}.m4a").write_bytes(b"x")
    return folder


def test_a_book_already_in_the_library_gets_its_order_and_keeps_its_place(tmp_path: Path) -> None:
    service, folder = _service(tmp_path), _folder(tmp_path)
    book = service.import_folder(folder, auto_link=False, prepare_transcription=False)
    assert [chapter["title"] for chapter in book["chapters"]] == ["第一幕", "第二幕", "第三幕"]
    # As an earlier version stored it: 一, 三, 二.
    parts = [(0, "第一幕"), (1, "第三幕"), (2, "第二幕")]
    with service.db.connect() as conn:
        for table, column in (("audiobook_files", "file_index"), ("audiobook_chapters", "chapter_index")):
            for index, title in parts:
                conn.execute(
                    f"UPDATE {table} SET {column}=?,start=?,end=? WHERE book_id=? AND title=?",
                    (index + 10, index * 100.0, index * 100.0 + 100.0, book["id"], title),
                )
            conn.execute(f"UPDATE {table} SET {column}={column}-10 WHERE book_id=?", (book["id"],))
    service.set_position(book["id"], 130.0)  # 30 s into 第三幕
    mark = service.add_bookmark(book["id"], "here")

    assert service.restore_file_order() == [book["id"]]
    again = service.book(book["id"])
    assert [chapter["title"] for chapter in again["chapters"]] == ["第一幕", "第二幕", "第三幕"]
    assert again["position"] == 230.0 and again["title"] == book["title"]
    assert [item["position"] for item in again["bookmarks"]] == [230.0] and mark
    assert service.restore_file_order() == []


def test_one_folder_under_two_spellings_is_one_audiobook(tmp_path: Path) -> None:
    service, folder = _service(tmp_path), _folder(tmp_path, unicodedata.normalize("NFC", "ガイド"))
    first = service.import_folder(folder, auto_link=False, prepare_transcription=False)
    other = Path(unicodedata.normalize("NFD", str(folder)))
    with service.db.connect() as conn:
        assert service._stored_path(conn, other) == folder.resolve()
        assert service._stored_path(conn, tmp_path / "other") == tmp_path / "other"
        # Taken twice by an earlier version: deleting one with its files keeps the folder.
        conn.execute(
            "INSERT INTO audiobooks(path,title,duration,position,finished,created_at,updated_at) "
            "VALUES(?,?,300,0,0,1,1)",
            (unicodedata.normalize("NFD", first["path"]), "ガイド"),
        )
        second = int(conn.execute("SELECT MAX(id) FROM audiobooks").fetchone()[0])
    assert service.delete_many([second], delete_files=True)["removed"] == [second]
    assert folder.is_dir()
    assert service.delete_many([first["id"]], delete_files=True)["ok"] and not folder.exists()
