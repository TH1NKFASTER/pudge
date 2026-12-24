"""Review round 11: manga pages and series, the phone's reading packages and revisions, OCR
quality kept with its subtitle, AniList links and statistics, double episodes."""

from __future__ import annotations

import io
import json
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from t71g05_support import write_volume

from pudge.database import Database

# Manga -------------------------------------------------------------------------------------


def _manga(tmp_path: Path):
    from pudge.manga import MangaService

    return MangaService(Database(tmp_path / "db.sqlite3"), cache_dir=tmp_path / "cache")


def test_a_page_size_is_read_from_its_header_only(tmp_path: Path) -> None:
    from pudge.manga import MangaService, _webp_size

    for lossless in (False, True):
        data = io.BytesIO()
        Image.new("RGB", (1234, 567)).save(data, format="WEBP", lossless=lossless)
        assert _webp_size(data.getvalue()[:64]) == (1234, 567)

    class Archive:
        read = 0

        def open(self, _name):
            outer = self

            class Handle(io.BytesIO):
                def read(self, size=-1):
                    outer.read = size
                    payload = io.BytesIO()
                    Image.new("RGB", (40, 60)).save(payload, format="PNG")
                    return payload.getvalue()

                def __enter__(self):
                    return self

                def __exit__(self, *_a):
                    return False

            return Handle()

    archive = Archive()
    assert MangaService._image_size(archive, "001.png") == (40, 60)
    assert 0 < archive.read <= 1 << 20


def test_a_damaged_first_page_does_not_break_the_manga_tab(tmp_path: Path) -> None:
    service = _manga(tmp_path)
    good = write_volume(tmp_path / "Good Vol 1.cbz")
    service.import_file(good)
    broken = tmp_path / "Broken Vol 1.cbz"
    with zipfile.ZipFile(broken, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        payload = io.BytesIO()
        Image.new("RGB", (40, 60)).save(payload, format="PNG")
        archive.writestr("001.png", payload.getvalue() * 4)
        archive.writestr("002.png", payload.getvalue())
    data = bytearray(broken.read_bytes())
    start = data.index(b"001.png") + len(b"001.png")
    for offset in range(start + 5, start + 60):
        data[offset] ^= 0xFF
    broken.write_bytes(bytes(data))
    try:
        service.import_file(broken)
    except Exception:  # noqa: BLE001 - the import may report the damage
        pass
    state = service.state()
    assert any("Good" in str(book.get("title")) for book in state["books"])


def test_removing_a_series_keeps_a_volume_moved_to_another_series(tmp_path: Path) -> None:
    service = _manga(tmp_path)
    ids = [
        int(service.import_file(write_volume(tmp_path / f"Foo Vol {number}.cbz"))["id"])
        for number in (1, 2, 3)
    ]
    service.set_metadata_override(ids[2], volume=1, series_title="Baz")
    assert sorted(service.series_member_ids(ids[0])) == sorted(ids[:2])
    service.remove_series(ids[0])
    remaining = [int(book["id"]) for book in service.state()["books"]]
    assert remaining == [ids[2]]


# Phone reading packages ------------------------------------------------------------------


def test_numbers_past_the_float_range_are_refused() -> None:
    from pudge.iphone_http import request_json

    with pytest.raises(ValueError):
        request_json(b'{"seconds": 1e999}')
    assert request_json(b'{"seconds": 1.5}') == {"seconds": 1.5}


def test_the_subtitle_revision_follows_the_study_provider() -> None:
    from pudge.iphone_media import IPhoneMedia

    row = {"subtitle_path": None, "embedded_subtitle_id": 3}
    jiten = IPhoneMedia._subtitle_revision(row)
    assert IPhoneMedia._subtitle_revision(row, "jiten") == jiten
    assert IPhoneMedia._subtitle_revision(row, "jpdb") != jiten


def test_a_mac_still_starting_never_reports_manga_as_deleted(tmp_path: Path) -> None:
    from pudge.iphone_media import MediaTemporaryError
    from pudge.iphone_reading import ReadingPackages

    reading = ReadingPackages.__new__(ReadingPackages)
    reading._watch_deletions = lambda: None

    def revisions(_kind, _item):
        raise MediaTemporaryError("The Mac is still starting")

    reading.revisions = revisions
    reading._deleted_at = lambda *_a: pytest.fail("marked as deleted")
    with pytest.raises(MediaTemporaryError):
        reading.check({"items": [{"kind": "manga", "id": 4}]})


def test_a_package_writer_that_cannot_start_ends_the_job(tmp_path: Path, monkeypatch) -> None:
    from pudge.iphone_reading import ReadingPackages

    reading = ReadingPackages.__new__(ReadingPackages)
    blocker = tmp_path / "reading"
    blocker.write_text("a file where the folder goes")
    reading.jobs = {"ln:1": {"state": "preparing"}}
    reading.media = SimpleNamespace(service=SimpleNamespace(api=None))
    monkeypatch.setattr(ReadingPackages, "folder", property(lambda self: blocker / "sub"))
    reading._worker("ln", 1, "r1")
    assert reading.jobs["ln:1"]["state"] != "preparing"


# OCR -------------------------------------------------------------------------------------


def test_an_ocr_subtitle_rejected_once_stays_rejected_from_the_cache(tmp_path: Path, monkeypatch) -> None:
    from pudge import ocr

    video = tmp_path / "ep.mkv"
    video.write_bytes(b"video")
    sup = tmp_path / "ep.sup"
    sup.write_bytes(b"PG")
    english = [ocr.OCRCue(index, index + 1.0, f"Hello there number {index}") for index in range(20)]

    def read(_video, _source, output):
        quality = ocr.evaluate_ocr_quality(english, 20)
        ocr.write_exact_srt([(cue.start, cue.end, cue.text) for cue in english], output)
        ocr.atomic_write_json(output.with_suffix(".quality.json"), quality)
        return output, {"reason": "ocr_ready", "quality": quality}

    monkeypatch.setattr(ocr, "_ocr_bitmap_source", read)
    first = ocr.image_subtitle_to_srt(video, tmp_path / "cache", subtitle_path=sup)
    assert first[1]["quality"]["accepted"] is False
    again = ocr.image_subtitle_to_srt(video, tmp_path / "cache", subtitle_path=sup)
    assert again[1]["reason"] == "cached" and again[1]["quality"]["accepted"] is False
    again[0].with_suffix(".quality.json").unlink()
    legacy = ocr.image_subtitle_to_srt(video, tmp_path / "cache", subtitle_path=sup)
    assert legacy[1]["quality"]["accepted"] is False  # judged again from its own text


# AniList and statistics -------------------------------------------------------------------


def test_only_anilist_links_or_numbers_name_an_anilist_entry() -> None:
    from pudge.anilist_tracking import parse_anilist_id

    assert parse_anilist_id("46102") == 46102
    assert parse_anilist_id("https://anilist.co/anime/46102/Odd-Taxi/") == 46102
    for wrong in ("https://myanimelist.net/anime/52991/Sousou", "anidb 123"):
        with pytest.raises(ValueError):
            parse_anilist_id(wrong)


def test_a_player_left_open_overnight_keeps_its_tracking_file(tmp_path: Path) -> None:
    from pudge.anilist_tracking import remove_stale_tracking_files

    run = tmp_path / "runs"
    run.mkdir()
    yesterday = run / "a.json"
    yesterday.write_text("{}")
    old = time.time() - 30 * 3600
    import os

    os.utime(yesterday, (old, old))
    remove_stale_tracking_files(run)
    assert yesterday.exists()


def test_a_restore_after_a_subtitle_upgrade_never_undoes_a_watch() -> None:
    from pudge.episode_state import transition_episode_state

    assert str(transition_episode_state("watched", "ready", trigger="subtitle_upgrade_restore")).endswith(
        "watched"
    )


def test_phone_time_from_before_delete_history_does_not_come_back(tmp_path: Path) -> None:
    from test_fix_iphone_clock_skew_stats import _activity_service, _interval
    from test_iphone_audio_repository import archived

    from pudge.iphone_service import IPhoneService

    service = IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")
    device, _manifest = archived(service)
    _activity_service(service, tmp_path)
    now = time.time()
    before = _interval("manga", 9, now - 600, **{"from": {"page": 1}, "to": {"page": 2}})
    assert service.media.record_activity(device, "Phone", [before])["results"][0]["status"] == "applied"
    service.media.api.consumption.delete_history()
    again = service.media.record_activity(device, "Phone", [before])
    assert again["results"][0]["status"] == "duplicate"


# Double episodes ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    path: Path
    name: str


def test_a_combined_subtitle_never_becomes_the_first_episode(tmp_path: Path) -> None:
    from pudge.double_episode import prepare_double_episode

    def srt(path: Path, end: float) -> Path:
        lines = []
        for index in range(1, 30):
            start = end * index / 30
            lines.append(
                f"{index}\n00:{int(start // 60):02}:{start % 60:06.3f} --> 00:{int(start // 60):02}:{start % 60 + 1:06.3f}\nこんにちは\n"
            )
        path.write_text("\n".join(lines).replace(".", ","), encoding="utf-8")
        return path

    first = Candidate(srt(tmp_path / "ep1.srt", 1380), "ep1")
    combined = Candidate(srt(tmp_path / "ep1-2.srt", 2800), "ep1-2")
    second = Candidate(srt(tmp_path / "ep2.srt", 1380), "ep2")
    cuts: list[tuple] = []

    def cut(_video, start, end, output):
        cuts.append((start, end))
        output.write_bytes(b"audio")
        return output

    def align(_part, candidates):
        return candidates[0], candidates[0].path, {}

    result = prepare_double_episode(
        tmp_path / "ep.mkv",
        [first, combined],
        [second],
        duration=2900.0,
        work_dir=tmp_path / "work",
        cut=cut,
        align=align,
        to_srt=lambda path: path,
    )
    assert cuts[0][1] < 2000, cuts
    assert result.subtitle is not None, result.reason
    assert not (tmp_path / "work" / "part-a.mkv").exists() and not (tmp_path / "work" / "part-b.mkv").exists()
    assert json.dumps(result.alignment["double_episode"]["first_candidate"]) == '"ep1"'


def test_cues_sent_without_words_get_a_new_revision_until_they_have_them(tmp_path: Path) -> None:
    from pudge.iphone_media import IPhoneMedia

    def server() -> IPhoneMedia:
        media = IPhoneMedia.__new__(IPhoneMedia)
        media.service = SimpleNamespace(root=tmp_path)
        return media

    media = server()
    assert media._untokenized_suffix(7) == ""
    media._note_untokenized(7, True)
    assert media._untokenized_suffix(7).startswith("-p")
    # The Mac starts again before the phone's next look: it still says so.
    media = server()
    assert media._untokenized_suffix(7).startswith("-p") and media._untokenized_suffix(8) == ""
    media._note_untokenized(7, False)
    assert server()._untokenized_suffix(7) == ""


# Visual novels -----------------------------------------------------------------------------

VN_STATE = (
    "window.VN = {running: true, status: 'reading', capture_count: 1, ocr_count: 1,"
    " transcript: [{id: 1, text: '今日はとても良い天\\n気ですね', frame_id: 3}],"
    " current_text: '今日はとても良い天\\n気ですね', current_frame_id: 3};"
    "__api.visual_novel_state = async () => window.VN;"
    "window.PARSES = [];"
    "__api.visual_novel_parse = async text => { window.PARSES.push(text);"
    " return {text, paragraphs: [text], tokens: [[]], vocabulary: []}; };"
)


def test_a_word_wrapped_over_two_rows_is_parsed_whole(page) -> None:
    result = page.run("setPage('visualnovels'); await __tick(100); return window.PARSES;", before=VN_STATE)
    assert result.value and all("\n" not in text for text in result.value)
    assert "今日はとても良い天気ですね" in result.value


def test_the_vn_page_does_not_redraw_the_same_line_every_poll(page) -> None:
    result = page.run(
        "setPage('visualnovels'); await __tick(100);"
        "const first = document.querySelector('#vnCurrent').firstChild;"
        "const list = document.querySelector('#vnTranscript').firstChild;"
        "await __tick(3000);"
        "return [document.querySelector('#vnCurrent').firstChild === first,"
        " document.querySelector('#vnTranscript').firstChild === list, window.PARSES.length];",
        before=VN_STATE,
    )
    assert result.value == [True, True, 1]


# Subtitle timing and text -------------------------------------------------------------------


def test_a_constant_correction_is_allowed_with_a_sign_over_dialogue() -> None:
    from pudge.syncing import _retime_cues_without_reordering

    cues = [(10.0, 16.0, "看板"), (11.0, 13.0, "こんにちは"), (20.0, 22.0, "さようなら")]
    repaired, details = _retime_cues_without_reordering(cues, [2.0, 2.0, 2.0])
    assert repaired is not None, details
    reordered, details = _retime_cues_without_reordering([(10.0, 11.0, "一"), (12.0, 13.0, "二")], [3.0, 0.0])
    assert reordered is None and details["reason"] == "cue_order_inversion"


def test_smoothing_never_invents_a_clock_half_way_across_a_jump() -> None:
    from pudge.syncing import _smooth_anchors

    anchors = [(100.0, 0.0), (200.0, 0.0), (300.0, 0.0), (400.0, 4.0), (500.0, 4.0)]
    offsets = [offset for _time, offset in _smooth_anchors(anchors)]
    assert set(offsets) <= {0.0, 4.0}, offsets


def test_a_short_subtitle_compared_with_itself_scores_a_match(tmp_path: Path) -> None:
    from pudge.subtitle_formats import write_srt
    from pudge.syncing import compare_timing_activity

    path = write_srt(
        [(float(index * 10), float(index * 10 + 3), "台詞") for index in range(10)], tmp_path / "short.srt"
    )
    assert compare_timing_activity(path, path)["weighted"] == pytest.approx(1.0)


def test_bracketed_lines_and_kana_asides_are_kept() -> None:
    from pudge.subtitle_formats import plain_subtitle_text

    assert (
        plain_subtitle_text("（何なのよ あいつ…）\n（絶対 許さない）")
        == "（何なのよ あいつ…）\n（絶対 許さない）"
    )
    assert plain_subtitle_text("大丈夫だよ（うそ）") == "大丈夫だよ（うそ）"
    assert plain_subtitle_text("（ヒロ）今日は") == "今日は"
    assert plain_subtitle_text("漢字（かんじ）を読む") == "漢字を読む"


def test_text_the_game_keeps_adding_shows_at_the_next_poll(page) -> None:
    result = page.run(
        "setPage('visualnovels'); await __tick(100);"
        "window.VN = {...window.VN, transcript: [{id: 1, text: '今日はとても良い天\\n気ですね', frame_id: 3}],"
        " current_text: '今日はとても良い天気ですね。明日も晴れ', current_text_id: 2};"
        "await __tick(350);"
        "return document.querySelector('#vnCurrent').textContent;",
        before=VN_STATE,
    )
    assert "明日も晴れ" in result.value


def test_the_whole_line_is_translated_from_its_button_and_the_translation_closes(page) -> None:
    result = page.run(
        "setPage('visualnovels'); await __tick(400);"
        "await __click('#vnTranslateAll'); await __tick(50);"
        "const open = document.querySelector('#pudgeTranslationPop').classList.contains('open');"
        "const shown = document.querySelector('#pudgeTranslationPop .pudge-translation-text')?.textContent;"
        "await __click('#pudgeTranslationPop [data-pudge-translation-close]'); await __tick(10);"
        "return [open, shown, document.querySelector('#pudgeTranslationPop').classList.contains('open')];",
        before=VN_STATE + "__api.translate_text = async text => ({translation: 'EN:' + text});",
    )
    assert result.value == [True, "EN:今日はとても良い天気ですね", False]


# Library database ------------------------------------------------------------------------------


def test_a_subtitle_on_an_unplugged_disk_keeps_the_episode_ready(tmp_path: Path, monkeypatch) -> None:
    from pudge import config
    from t71g08_support import subtitle_library

    manager, video, _calls = subtitle_library(tmp_path, monkeypatch)
    episode = manager.db.episode_by_path(video)
    assert episode.state == "ready"
    subtitle = episode.subtitle_path
    subtitle.unlink()
    monkeypatch.setattr(config, "_on_absent_volume", lambda path: str(path) == str(subtitle))
    manager.db.repair_stale_subtitle_selections()
    kept = manager.db.episode_by_path(video)
    assert kept.state == "ready" and kept.subtitle_path == subtitle
