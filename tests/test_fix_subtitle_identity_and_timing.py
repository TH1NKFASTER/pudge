"""Audit of 0.8.2 (P1/P2): the subtitle timing and words belong to the subtitle they were made for.

- mpv's playback save repeated its delay every few seconds, and its zero erased a timing set on
  the phone meanwhile: only a delay changed in mpv (z/x, the reset key) is a change now.
- A timing set on the phone offline for the subtitle it had was taken for the subtitle the Mac
  put in its place meanwhile: the phone sends which subtitle it was set for.
- An embedded track was known by its number alone: another video file put in place of the
  episode's kept the cue revision (the phone kept the old cues) and the delay.
- An external subtitle was known by its path and size: a re-timed subtitle of the same size kept
  the delay set for the old timing.
- The episode's word list stayed the one of a subtitle replaced since, even when asked again.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from pudge import subtitle_delay
from pudge.database import Database
from pudge.iphone_media import IPhoneMedia, MediaError
from pudge.manager_models import LibraryAnime, LibraryEpisode
from pudge.playback_save import save_playback
from pudge.subtitle_delay import remember_subtitle_delay, remembered_subtitle_delay, subtitle_identity
from tests.lua_harness import ANILIST, needs_lua, run_mpv_scenario

SRT = "1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n"


@pytest.fixture
def library(tmp_path):
    db = Database(tmp_path / "library.sqlite3")
    video = tmp_path / "Show - 01.mkv"
    sub = tmp_path / "Show - 01.srt"
    video.write_bytes(b"video")
    sub.write_text(SRT, encoding="utf-8")
    db.upsert_anime(LibraryAnime(media_id=1, title="Show", status="CURRENT", progress=0))
    db.upsert_episode(LibraryEpisode(1, "Show", 1, video, subtitle_path=sub, state="ready"))
    media = IPhoneMedia(SimpleNamespace(db=db, root=tmp_path))
    with db.connect() as conn:
        episode_id = conn.execute("SELECT id FROM episodes").fetchone()[0]
    return db, video, sub, media, episode_id


def _embedded(db, media, video, sid=2):
    with db.connect() as conn:
        conn.execute("UPDATE episodes SET subtitle_path=NULL,embedded_subtitle_id=?", (sid,))
    with db.connect() as conn:
        episode_id = conn.execute("SELECT id FROM episodes").fetchone()[0]
    return media._episode_row(episode_id)


def _later(path: Path, data: bytes) -> None:
    """The file written again a moment later (another file in its place)."""
    stat = path.stat()
    path.write_bytes(data)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))


# --------------------------------------------------------------------- mpv's repeated delay


def test_a_heartbeat_repeating_mpvs_delay_keeps_the_phones_timing(library):
    db, video, sub, media, episode_id = library
    media.episode_subtitle_delay(episode_id, {"ms": 1500})
    row = media._episode_row(episode_id)
    save_playback(
        db, video, position=45, duration=1000, sub_delay=0, subtitle=str(sub), session="a", sequence=3
    )
    assert media._subtitle_delay_ms(row) == 1500
    # Changed in mpv (z/x): that one counts.
    save_playback(
        db,
        video,
        position=50,
        duration=1000,
        sub_delay=0.8,
        subtitle=str(sub),
        session="a",
        sequence=4,
        sub_delay_changed=True,
    )
    assert media._subtitle_delay_ms(row) == 800


def test_a_carried_delay_mpv_still_shows_is_marked_kept(library, monkeypatch):
    db, video, sub, _media, _episode_id = library
    monkeypatch.setattr(subtitle_delay, "CARRY_KEPT_AFTER_SECONDS", 0.0)
    assert subtitle_delay.remember_carried_delay(db, video, 0.35, subtitle=sub, episodes=2, release="r")
    save_playback(db, video, position=30, duration=1000, sub_delay=0.35, subtitle=str(sub))
    stored = json.loads(db.get_state(subtitle_delay.state_key(video)))
    assert stored["origin"] == "carried" and stored["kept"] is True


# --------------------------------------------------------------------- the phone's timing


def test_a_timing_set_for_a_replaced_subtitle_stays_on_the_phone(tmp_path):
    from pudge.iphone_service import IPhoneService

    service = IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")
    service.api = SimpleNamespace(
        config=SimpleNamespace(
            paths=SimpleNamespace(cache_dir=tmp_path / "cache"),
            playback=SimpleNamespace(skip_segments_enabled=False),
        )
    )
    video, sub = tmp_path / "Show - 01.mkv", tmp_path / "Show - 01.srt"
    video.write_bytes(b"video")
    sub.write_text(SRT, encoding="utf-8")
    service.db.upsert_anime(LibraryAnime(media_id=1, title="Show", status="CURRENT", progress=0))
    service.db.upsert_episode(LibraryEpisode(1, "Show", 1, video, subtitle_path=sub, state="ready"))
    media = service.media
    (item,) = media.episodes()["items"]
    old = item["subtitleSource"]
    assert len(old) == 16 and str(sub) not in json.dumps(item)
    _later(sub, SRT.replace("こんにちは", "さようなら").encode())
    with pytest.raises(MediaError):
        media.episode_subtitle_delay(item["id"], {"ms": -900, "source": old})
    assert media.episodes()["items"][0]["subtitleDelayMs"] == 0
    new = media.episodes()["items"][0]["subtitleSource"]
    assert new != old
    assert media.episode_subtitle_delay(item["id"], {"ms": -900, "source": new})["ms"] == -900
    # Older phones send no source: taken as before.
    assert media.episode_subtitle_delay(item["id"], {"ms": 300})["ms"] == 300
    assert media.episodes()["items"][0]["subtitleDelayMs"] == 300


def test_a_retimed_subtitle_of_the_same_size_does_not_keep_the_old_delay(library):
    db, video, sub, media, episode_id = library
    media.episode_subtitle_delay(episode_id, {"ms": 1500})
    row = media._episode_row(episode_id)
    before = media._subtitle_revision(row)
    _later(sub, sub.read_bytes().replace(b"01,000", b"00,000"))
    assert media._subtitle_revision(row) != before
    assert media._subtitle_delay_ms(row) == 0


def test_an_embedded_track_belongs_to_its_video_file(library):
    db, video, _sub, media, _episode_id = library
    row = _embedded(db, media, video)
    revision, identity = media._subtitle_revision(row), subtitle_identity(None, 2, video=video)
    remember_subtitle_delay(db, video, 1.2, embedded_sid=2, source=identity)
    assert remembered_subtitle_delay(db, video, embedded_sid=2) == 1.2
    _later(video, b"a better release")
    assert media._subtitle_revision(row) != revision
    assert subtitle_identity(None, 2, video=video) != identity
    assert remembered_subtitle_delay(db, video, embedded_sid=2) is None


def test_delays_stored_before_still_apply(library):
    db, video, sub, media, episode_id = library
    resolved = video.resolve()
    legacy = f"file:{sub.resolve()}:{sub.stat().st_size}"
    db.set_state(
        subtitle_delay.state_key(resolved),
        json.dumps({"seconds": 0.6, "subtitle": legacy, "source": legacy, "updated_at": 1.0}),
    )
    assert media._subtitle_delay_ms(media._episode_row(episode_id)) == 600
    db.set_state(subtitle_delay.state_key(resolved), json.dumps({"seconds": -0.4, "subtitle": "sid:2"}))
    assert remembered_subtitle_delay(db, resolved, embedded_sid=2) == -0.4


# --------------------------------------------------------------------- the episode's words


def test_the_word_list_follows_a_new_subtitle(library, monkeypatch):
    from pudge import episode_words as ew
    from pudge.config import AppConfig
    from pudge.consumption import ConsumptionLedger
    from pudge.consumption_words import WordUnits

    db, video, sub, _media, _episode_id = library
    api = SimpleNamespace(consumption=ConsumptionLedger(db), config=AppConfig(), light_novels=None)
    units = WordUnits(db)
    worker = ew.EpisodeWords(api)
    newer = sub.with_name("Show - 01.better.srt")
    newer.write_text(SRT.replace("こんにちは", "ねこ"), encoding="utf-8")
    parsed: list[Path] = []
    monkeypatch.setattr(worker, "_gate", lambda **kw: "")
    monkeypatch.setattr(ew, "resolve_episode_review_subtitle", lambda **kw: (kw["subtitle_path"], {}))

    def words_of(_service, path, _cache):
        parsed.append(Path(path))
        return [[0, 2, [[1 if Path(path) == sub else 2, 0]]]]

    monkeypatch.setattr(ew, "episode_cue_words", words_of)

    def first_word(force: bool = False) -> int:
        cues, _where = worker._episode_cues(units, db.episode_by_path(video), bulk=False, force=force)
        return cues[0][2][0][0]

    assert first_word() == 1 and first_word() == 1 and len(parsed) == 1  # kept once counted
    assert db.set_subtitle_ready(video, newer)
    assert first_word(force=True) == 2 and len(parsed) == 2
    # Words stored before they named their subtitle are this one's once, then named.
    key = ew._unit_key(api, db.episode_by_path(video))
    units.store(key, {"cues": [[0, 2, [[7, 0]]]]})
    assert first_word() == 7 and first_word() == 7 and len(parsed) == 2
    assert units.lookup([key])[key][1]["subtitle"] == ew._cues_source(db.episode_by_path(video))


# --------------------------------------------------------------------- the mpv script


@needs_lua
def test_mpv_marks_only_a_delay_changed_there(tmp_path: Path) -> None:
    run_mpv_scenario(
        tmp_path,
        """
        sim.set('duration', 1440)
        sim.set('time-pos', 100)
        sim.set('current-tracks/sub/external-filename', '/subs/Show - 05.srt')
        sim.set('sub-delay', 0)        -- the launch value
        sim.fire('file-loaded')
        sim.play(11)
        local first = sim.commands('%-%-playback%-save')
        assert(#first >= 1, 'periodic save')
        assert(first[#first]:find('--playback-sub-delay 0.000', 1, true), first[#first])
        assert(not first[#first]:find('--playback-sub-delay-changed', 1, true), first[#first])
        sim.set('sub-delay', 1.5)      -- z/x
        sim.play(11)
        local changed = sim.commands('%-%-playback%-save')
        assert(#changed > #first, 'the change is saved')
        assert(changed[#changed]:find('--playback-sub-delay 1.500', 1, true), changed[#changed])
        assert(changed[#changed]:find('--playback-sub-delay-changed', 1, true), changed[#changed])
        sim.play(11)
        local later = sim.commands('%-%-playback%-save')
        assert(#later > #changed, 'a later periodic save')
        assert(later[#later]:find('--playback-sub-delay 1.500', 1, true), later[#later])
        assert(not later[#later]:find('--playback-sub-delay-changed', 1, true), later[#later])
        """,
        env={
            "PUDGE_PLAYBACK_ENABLED": "1",
            "PUDGE_PLAYBACK_VIDEO": "/media/Show - 05.mkv",
            "PUDGE_PLAYBACK_INTERVAL": "10",
            "PUDGE_SUBTITLE_PATH": "/subs/Show - 05.srt",
        },
        scripts=[ANILIST],
    )
