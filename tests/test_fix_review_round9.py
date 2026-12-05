"""Review round 9: what the line-by-line review of the changes since round 8 found.

* jpdb word colours on the phone waited for jpdb with no time limit (up to 30 s per chapter
  or subtitle track when jpdb was slow): they now keep the Jiten path's budget.
* Places of one phone: a save continuing the place (base == revision) was dropped as
  "outdated" when the phone's clock read earlier than the place's; an explicit finish too.
  A phone's stale candidates of its own came back as "Different position" once the Mac saved.
* Files added from the phone: a whole file with the wrong SHA-256 failed for two days (kept as
  complete); a CBZ whose import failed was lost (moved away, then "moved back" from nowhere)
  or left in the manga imports folder; an unknown import said "Access was revoked".
* After a video: a Cmd+Tab to Pudge as the episode ended behind a browser was undone; an app
  that came over the video in the second before mpv exited became the app given the focus
  back; the next episode's video (autoplay) was covered by Pudge.
* The Mac's audiobook chapters: an unknown duration left the chapter being listened to
  "ahead"; the JS kana reader disagreed with the Mac's for a digit without its own bracket.
Invented data only.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_fix_cmd_tab_brings_the_video_back import MPV, PUDGE, SAFARI, _focus
from test_iphone_audio_repository import archived, checkpoint, service  # noqa: F401
from test_iphone_media import _api
from test_iphone_media import service as media_service  # noqa: F401

from pudge import iphone_media

STEAM = 900
MPV_NEXT = 301


# ----------------------------------------------------------------- jpdb colours, budget


def test_jpdb_word_colours_keep_the_time_budget(media_service, monkeypatch):  # noqa: F811
    monkeypatch.setattr(iphone_media, "_LIVE_STATE_SECONDS", 0.2)

    def slow(pairs):
        time.sleep(2)
        return [{"ok": True, "wordId": 1, "readingIndex": 0}]

    media_service.api = _api(
        light_novels=SimpleNamespace(
            settings=lambda: SimpleNamespace(study_backend="jpdb"),
            study_token_namespace=lambda: "jpdb",
            jpdb_live_states=slow,
        )
    )
    started = time.monotonic()
    assert media_service.media._live_states([(1, 0)]) == {}
    assert time.monotonic() - started < 1.0
    # In time: the states are used.
    media_service.api.light_novels.jpdb_live_states = lambda pairs: [
        {"ok": True, "wordId": 1, "readingIndex": 0},
        {"ok": False, "wordId": 2, "readingIndex": 0},
    ]
    assert list(media_service.media._live_states([(1, 0), (2, 0)])) == [(1, 0)]


# ----------------------------------------------------------------- places of one phone


def _save(manifest, device, *, base, position, observed, reason="periodic"):
    return {
        **checkpoint(manifest, device, base=base, position=position, reason=reason),
        "observedAt": observed,
    }


def test_a_save_continuing_the_place_goes_in_whatever_the_phones_clock_says(service):  # noqa: F811
    phone, manifest = archived(service)
    service.record_checkpoint(phone, _save(manifest, phone, base=0, position=10000, observed=5_000_000))
    # The phone's clock was put back; the next session continues the place it knows.
    receipt = service.record_checkpoint(
        phone, _save(manifest, phone, base=1, position=20000, observed=4_000_000)
    )
    assert receipt["status"] == "accepted"
    assert service.progress(manifest["assetId"])["selected"]["positionMs"] == 20000
    # A start over of an earlier session arriving late does not put the place back.
    late = _save(manifest, phone, base=0, position=0, observed=3_000_000, reason="reset")
    assert service.record_checkpoint(phone, late)["status"] == "outdated"
    assert service.progress(manifest["assetId"])["selected"]["positionMs"] == 20000


def test_a_phones_stale_candidates_stay_gone_after_another_device_saves(service):  # noqa: F811
    phone, manifest = archived(service)
    asset = manifest["assetId"]
    service.record_checkpoint(phone, _save(manifest, phone, base=0, position=30000, observed=2_000_000))
    own = _save(manifest, phone, base=0, position=10000, observed=1_000_000, reason="stop")
    with service.db.connect() as conn:  # kept before own sessions stopped conflicting
        conn.execute(
            "UPDATE iphone_progress SET conflicts=? WHERE asset=?",
            (json.dumps([{**own, "receivedAt": 1}]), asset),
        )
    mac = _save(manifest, "mac", base=1, position=31000, observed=3_000_000, reason="pause")
    assert service.record_checkpoint("mac", mac)["status"] == "accepted"
    assert service.progress(asset)["conflicts"] == []


# ----------------------------------------------------------------- files from the phone


def _import_service(tmp_path: Path):
    from pudge.database import Database
    from pudge.iphone_service import IPhoneService

    return IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")


def _plan(service, device, data, name):
    return service.begin_library_import(
        device, {"fileName": name, "sizeBytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    )


def test_a_whole_file_with_the_wrong_bytes_is_sent_again_from_the_start(tmp_path) -> None:
    service = _import_service(tmp_path)
    device, data = str(uuid.uuid4()), b"0123456789"
    plan = _plan(service, device, data, "Sample 1.epub")
    service.library_import_chunk(device, plan["importId"], 0, b"0123456780")
    with pytest.raises(ValueError, match="SHA-256"):
        service.commit_library_import(device, plan["importId"])
    assert _plan(service, device, data, "Sample 1.epub")["offset"] == 0


def test_a_failed_cbz_import_keeps_the_upload_and_leaves_no_copy(tmp_path) -> None:
    service = _import_service(tmp_path)
    imports = tmp_path / "manga-imports"
    device, data = str(uuid.uuid4()), b"not really a volume"

    def broken(values):
        raise RuntimeError("the archive cannot be read")

    service.api = SimpleNamespace(
        manga=SimpleNamespace(imports_dir=imports), import_dropped_paths=broken, logger=None
    )
    plan = _plan(service, device, data, "Sample 01.cbz")
    service.library_import_chunk(device, plan["importId"], 0, data)
    with pytest.raises(RuntimeError, match="cannot be read"):  # the real error, not FileNotFoundError
        service.commit_library_import(device, plan["importId"])
    assert not list(imports.glob("*")) and _plan(service, device, data, "Sample 01.cbz")["offset"] == len(
        data
    )
    # Read but not a volume (no pages): not kept in the imports folder either.
    service.api.import_dropped_paths = lambda values: {"imports": [], "failed": [{"name": "Sample 01.cbz"}]}
    service.commit_library_import(device, plan["importId"])
    assert not list(imports.glob("*"))


def test_an_unknown_import_is_not_an_access_error(tmp_path) -> None:
    service = _import_service(tmp_path)
    with pytest.raises(KeyError):
        service.commit_library_import(str(uuid.uuid4()), str(uuid.uuid4()))


# ----------------------------------------------------------------- after a video


def test_an_app_that_came_over_the_closing_video_is_not_given_the_focus() -> None:
    focus, brought, _lines, ages, clock = _focus()
    ages["keyboard"], ages["click"] = 30.0, 30.0
    focus.activated(PUDGE, "pudge")
    focus.activated(MPV, "mpv")
    clock.now += 60.0
    focus.activated(STEAM, "Steam")  # over the video as its window closed, before mpv exited
    clock.now += 0.3
    assert focus.terminated(MPV) is True
    assert focus.return_pid == PUDGE
    clock.now += 0.2
    assert focus.activated(STEAM, "Steam") is True and brought == [PUDGE]


def test_the_next_episodes_video_is_not_covered() -> None:
    focus, brought, _lines, ages, clock = _focus()
    ages["keyboard"], ages["click"] = 30.0, 30.0
    focus.is_player = lambda pid, name="": pid in {MPV, MPV_NEXT}
    focus.activated(MPV, "mpv")
    clock.now += 60.0
    focus.terminated(MPV)
    clock.now += 0.3
    focus.activated(MPV_NEXT, "mpv")  # autoplay: the next episode
    clock.now += 0.3
    assert focus.activated(SAFARI, "Safari") is False and brought == []


# ----------------------------------------------------------------- the Mac's page


def test_an_unknown_duration_keeps_the_chapter_being_listened_to_current(page) -> None:
    result = page.run(
        r"""
        setPage('audiobooks'); await __tick(300);
        const card = '[data-audiobook-id="5"]';
        await __click(`${card} .audiobook-chapters summary`); await __tick(50);
        const states = [...document.querySelectorAll(`${card} .chapter-list button`)].map(b => b.dataset.chapterState);
        return {states, kana: [PudgeJitenWords.kana('1ケ[か]月[げつ]'), PudgeJitenWords.kana('お茶[ちゃ]'),
                               PudgeJitenWords.kana('1[いっ]カ[か]月[げつ]')]};
        """,
        before=r"""
        const BOOK = {id: 5, title: 'Audio', duration: 0, position: 400, speed: 1, bookmarks: [], playing: false,
          chapters: [{title: 'One', start: 0}, {title: 'Two', start: 300}]};
        __api.audiobook_state = async () => ({books: [BOOK]});
        """,
    )
    assert result.value["states"] == ["listened", "current"]
    # The Mac's one rule (pudge/jiten_ruby.py): a digit without its own bracket stays.
    assert result.value["kana"] == ["1かげつ", "おちゃ", "いっかげつ"]


# ----------------------------------------------------------------- release names


def test_names_ending_in_box_or_pack_keep_their_season_and_dotted_names_their_episode() -> None:
    from pudge.providers.nyaa import _season_number, release_episode

    assert _season_number("[Grp] Jukebox 2 - 05") == 2 and _season_number("[Grp] Wolfpack 2 - 05") == 2
    assert _season_number("[Grp] Show Box 2 - 05") is None  # a box set's second box
    assert release_episode("Kaiju.No.8.05.1080p.WEB.H264") == 5
    assert release_episode("[Grp] Evangelion 3.33 [BD]") is None  # still the name's number


def test_bare_years_in_more_spellings_and_an_entry_named_with_its_year() -> None:
    from pudge.manager_models import LibraryAnime
    from pudge.providers.nyaa import release_identity_mismatch_reason

    frog = LibraryAnime(
        media_id=1, title="Keroro Gunsou", titles=["Sgt. Frog"], format="TV", season_year=2004, episodes=12
    )
    for name in (
        "[ToonsHub] Sgt Frog 2026 - S01E06 1080p CR WEB-DL",
        "Sgt.Frog.2026.S01E06.1080p.WEB.H264-GRP",
    ):
        assert release_identity_mismatch_reason(frog, name) == "cross-season-year"
    remake = LibraryAnime(
        media_id=2, title="Ranma 1/2 (2024) 2nd Season", titles=[], format="TV", season_year=2025, episodes=12
    )
    original = "Ranma 1-2 1989 S02E05 1080p NF WEB-DL MULTi AAC2.0 H.264-VARYG"
    assert release_identity_mismatch_reason(remake, original) == "cross-season-year"
    assert release_identity_mismatch_reason(remake, "Ranma 1-2 2024 S02E05 1080p NF WEB-DL") is None
