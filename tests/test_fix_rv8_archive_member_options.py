"""Review round 8 (security): an archive's member names are never options of the unpacker.

A light-novel volume torrent's archive is unpacked with bsdtar, given the names of the
members to take. The names come from the archive (from whoever made it), and bsdtar read a
first name like "--use-compress-program=<program> vol 4.txt" as an option and ran that
program. The names now follow "--". Invented names only; the program in the test is ``false``.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from pudge.providers import jimaku

NAME = "--use-compress-program=false vol 4.txt"


def test_the_member_names_follow_the_end_of_the_options(tmp_path: Path, monkeypatch) -> None:
    commands: list[list[str]] = []
    monkeypatch.setattr(jimaku, "find_bsdtar", lambda: "/usr/bin/bsdtar")
    monkeypatch.setattr(jimaku, "find_7zip", lambda: None)

    def run(command, root, **kwargs):
        commands.append(list(command))
        return 0, ""

    monkeypatch.setattr(jimaku, "run_extraction", run)
    root = tmp_path / "out"
    root.mkdir()
    jimaku.unpack_archive(
        tmp_path / "volume.7z", root, limit=None, timeout=5, members=[NAME, "[G] Vol 4.epub"]
    )
    assert commands[0][-3:] == ["--", NAME, r"\[G\] Vol 4.epub"]
    # The whole archive: no names, nothing after the options.
    jimaku.unpack_archive(tmp_path / "volume.7z", root, limit=None, timeout=5)
    assert commands[1][-2:] == ["-C", str(root)]


@pytest.mark.skipif(jimaku.find_bsdtar() is None, reason="needs bsdtar")
def test_bsdtar_unpacks_a_member_named_like_an_option(tmp_path: Path) -> None:
    archive = tmp_path / "volume.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr(NAME, "本文")
    root = tmp_path / "out"
    root.mkdir()
    jimaku.unpack_archive(archive, root, limit=10_000_000, timeout=30, members=[NAME])
    assert (root / NAME).read_text("utf-8") == "本文"


def test_a_member_declaring_a_false_size_is_read_in_bounded_chunks(tmp_path: Path) -> None:
    from pudge.archive_limits import ArchiveTooLargeError, read_member

    archive = tmp_path / "bomb.epub"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as handle:
        handle.writestr("OEBPS/a.xhtml", b"\0" * (50 * 1024 * 1024))
    data = bytearray(archive.read_bytes())
    # Declare 10 bytes in the local header and the central directory.
    for marker, offset in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
        at = data.find(marker)
        data[at + offset : at + offset + 4] = (10).to_bytes(4, "little")
    archive.write_bytes(bytes(data))
    with zipfile.ZipFile(archive) as handle:
        with pytest.raises((ArchiveTooLargeError, zipfile.BadZipFile)):
            read_member(handle, "OEBPS/a.xhtml", limit=1024 * 1024)


def test_an_lzma_member_is_refused(tmp_path: Path) -> None:
    from pudge.archive_limits import ArchiveTooLargeError, read_member

    archive = tmp_path / "volume.cbz"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_LZMA) as handle:
        handle.writestr("001.jpg", b"jpeg")
    with zipfile.ZipFile(archive) as handle, pytest.raises(ArchiveTooLargeError):
        read_member(handle, "001.jpg", limit=1024)
