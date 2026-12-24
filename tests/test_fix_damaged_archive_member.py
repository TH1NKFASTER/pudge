"""One damaged file in an archive costs itself, not everything around it.

zipfile reports broken deflate data as ``zlib.error``, which only some readers expected: one
damaged zip on Jimaku (or in a subtitle folder) ended the whole subtitle search of an episode with
an error, every time, though other files had been found. ``archive_limits`` now reports it as any
other damage (``BadZipFile``). Invented data only.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from pudge.archive_limits import TEXT_MEMBER_LIMIT, extract_member, read_member
from pudge.filename import parse_anime_filename
from pudge.local_search import find_local_subtitles
from pudge.providers.jimaku import _extract_archive_all


def _srt(mark: str) -> str:
    return "".join(
        f"{i}\n00:{i // 60:02d}:{i % 60:02d},000 --> 00:{i // 60:02d}:{i % 60:02d},900\n{mark}の台詞その{i * 7919}\n\n"
        for i in range(1, 400)
    )


def _zip(path: Path, members: dict[str, str | bytes], *, damaged: str) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    with zipfile.ZipFile(path) as archive:
        info = archive.getinfo(damaged)
        start = info.header_offset + 30 + len(info.filename.encode("utf-8"))
    data = bytearray(path.read_bytes())
    for index in range(start + 5, start + 60):
        data[index] ^= 0xFF
    path.write_bytes(data)
    return path


def test_broken_data_is_reported_as_a_damaged_archive(tmp_path) -> None:
    path = _zip(tmp_path / "a.zip", {"one.srt": _srt("あ"), "two.srt": _srt("い")}, damaged="one.srt")
    with zipfile.ZipFile(path) as archive:
        with pytest.raises(zipfile.BadZipFile, match="one.srt"):
            read_member(archive, "one.srt", limit=TEXT_MEMBER_LIMIT)
        with pytest.raises(zipfile.BadZipFile):
            extract_member(archive, "one.srt", tmp_path / "one.srt", limit=TEXT_MEMBER_LIMIT)
        assert read_member(archive, "two.srt", limit=TEXT_MEMBER_LIMIT).decode() == _srt("い")
    assert [item.name for item in tmp_path.iterdir()] == ["a.zip"]  # no half of it left behind


def test_the_other_files_of_a_jimaku_archive_are_still_used(tmp_path) -> None:
    video = tmp_path / "Show - 02.mkv"
    names = ["Show - 02 [Web].ja.srt", "Show - 02 [TV].ja.srt", "Show - 03.ja.srt"]
    path = _zip(tmp_path / "Show.zip", {name: _srt(name[-12]) for name in names}, damaged=names[0])
    found = _extract_archive_all(path, parse_anime_filename(video.name), video, tmp_path, True)
    assert [name for _path, name, _score in found] == [names[1]]


def test_a_damaged_archive_in_a_subtitle_folder_does_not_end_the_search(tmp_path) -> None:
    folder, cache = tmp_path / "subtitles", tmp_path / "cache"
    folder.mkdir()
    video = tmp_path / "videos" / "Show - 02.mkv"
    video.parent.mkdir()
    video.write_bytes(b"v")
    _zip(folder / "Show.zip", {"Show - 02.ja.srt": _srt("う")}, damaged="Show - 02.ja.srt")
    (folder / "Show - 02.ja.srt").write_text(_srt("え"), encoding="utf-8")
    found = find_local_subtitles(video, parse_anime_filename(video.name), [folder], cache, 100)
    assert [item.path for item in found] == [folder / "Show - 02.ja.srt"]


def test_a_damaged_manga_page_is_a_readable_refusal_on_the_phone(tmp_path) -> None:
    from pudge.iphone_media import IPhoneMedia, MediaError

    picture = io.BytesIO()
    Image.effect_noise((300, 420), 60).save(picture, "BMP")
    path = _zip(tmp_path / "v.cbz", {"1.bmp": picture.getvalue()}, damaged="1.bmp")
    media = object.__new__(IPhoneMedia)
    manga = SimpleNamespace(_book=lambda _id: {"path": str(path)}, _pages=lambda _path: ["1.bmp"])
    media.service = SimpleNamespace(api=SimpleNamespace(manga=manga))
    with pytest.raises(MediaError, match="1.bmp"):
        media.manga_page(1, 0)


def test_an_archive_zipfile_cannot_open_is_a_damaged_one_everywhere(tmp_path) -> None:
    """A name that is not the UTF-8 it claims to be: zipfile raises UnicodeDecodeError."""
    from pudge.light_novels import LightNovelService
    from pudge.manga import MangaService

    video = tmp_path / "Show - 02.mkv"
    path = tmp_path / "Show.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("第02話.ja.srt", _srt("お"))
    path.write_bytes(path.read_bytes().replace("第".encode(), b"\x91\xe6 "))
    with pytest.raises(UnicodeDecodeError):
        zipfile.ZipFile(path)
    assert _extract_archive_all(path, parse_anime_filename(video.name), video, tmp_path, True) == []
    with pytest.raises(zipfile.BadZipFile):
        MangaService._pages(path)
    book = path.rename(tmp_path / "Show.epub")
    assert object.__new__(LightNovelService).is_probably_japanese_source(book) is False
