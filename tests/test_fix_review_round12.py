"""Review round 12: what the review of the changes since round 11 (and the logs) found.

* Black Clover 2nd Season E9 ("[SubsPlease] Black Clover - 179") was repaired and prepared
  again on every poll since it downloaded, about 200 times a day: its absolute number has no
  mapping without the network for a season of unknown length, so the completed-download check
  never matched its row; the repair wrote the same row again (back to Waiting) and queued its
  subtitles. The download's own episode is what the check expects there now, and a repair that
  would write the row as it is writes nothing.
* The identity ledger kept the file's provisional identity (recorded before its episode was
  known): its path is unique there, so the identity with the episode failed on every poll.
* Moving a cold open, the music mark before its first line stayed on the old clock and ran
  over the moved lines.
* Statistics: a prefetch background work held back is logged; the stamp reads no unindexed
  column of the 90 MB light-novel parse table.

Invented data only.
"""

from __future__ import annotations

import logging
from pathlib import Path

from pudge import statistics_cache
from pudge.config import AppConfig
from pudge.database import Database
from pudge.identity import IdentityResolver, MediaIdentity
from pudge.manager import AnimeManager
from pudge.manager_models import DownloadItem, LibraryAnime, LibraryEpisode
from pudge.pipeline_cache import pipeline_steps_version
from pudge.statistics_cache import StatisticsCache
from pudge.subtitles import cold_open

MEDIA = 310077


def _manager(tmp_path: Path, monkeypatch, probes: list[str]) -> AnimeManager:
    cfg = AppConfig()
    cfg.config_path = tmp_path / "config.toml"
    cfg.library.database_path = tmp_path / "library.sqlite3"
    cfg.library.root_dir = tmp_path / "library"
    cfg.library.root_dir.mkdir(parents=True, exist_ok=True)
    cfg.paths.cache_dir = tmp_path / "cache"
    cfg.library.cover_cache_dir = tmp_path / "cache" / "covers"

    def probe(path, **_kwargs):
        probes.append(str(path))
        return ("none", None)

    monkeypatch.setattr("pudge.manager.japanese_subtitle_source", probe)
    monkeypatch.setattr("pudge.manager.japanese_subtitle_details", lambda *_a, **_k: ("none", None, None))
    manager = AnimeManager(cfg, log=lambda _message: None)
    # A later season of a long-running show, its length not known yet.
    manager.db.upsert_anime(
        LibraryAnime(media_id=MEDIA, title="Show 2nd Season", episodes=None, status="RELEASING")
    )
    # Without the network the absolute 179 maps to no local episode.
    monkeypatch.setattr(AnimeManager, "_media_episode_from_release", lambda *_a, **_k: None)
    monkeypatch.setattr(AnimeManager, "_download_name_media_episode", lambda *_a, **_k: None)
    return manager


def _download(manager: AnimeManager, *, row: bool) -> Path:
    folder = manager.config.library.root_dir / "Show 2nd Season"
    folder.mkdir(exist_ok=True)
    video = folder / "[SubsPlease] Show - 179 (1080p) [3F5C3C5F].mkv"
    video.write_bytes(b"video")
    torrent_hash = "ea" * 20
    if row:
        manager.db.upsert_episode(
            LibraryEpisode(
                media_id=MEDIA,
                title="Show 2nd Season",
                episode=9,
                media_episode=9,
                release_episode=179,
                video_path=video.resolve(),
                subtitle_path=None,
                state="ready",
                torrent_hash=torrent_hash,
            )
        )
    manager.db.upsert_download(
        DownloadItem(
            torrent_hash=torrent_hash,
            name=video.name,
            state="complete",
            progress=1.0,
            save_path=str(folder),
            content_path=str(video.resolve()),
            media_id=MEDIA,
            episode=9,
            media_episode=9,
            release_episode=179,
            completed_on=10,
        )
    )
    return video


def test_a_ready_episode_of_an_unmapped_absolute_number_is_left_alone(tmp_path: Path, monkeypatch) -> None:
    probes: list[str] = []
    manager = _manager(tmp_path, monkeypatch, probes)
    video = _download(manager, row=True)
    for _ in range(4):
        manager.reconcile_completed_download_rows_from_poll()
        manager.reconcile_completed_download_rows()
    row = manager.db.episode_by_path(video.resolve())
    assert (row.media_episode, row.release_episode, row.state) == (9, 179, "ready")
    assert probes == []  # the video is not probed again (it was on every poll)
    assert not [job for job in manager.db.subtitle_jobs() if str(job["video_path"]) == str(video.resolve())]


def test_a_missing_row_is_written_once_and_then_kept(tmp_path: Path, monkeypatch) -> None:
    probes: list[str] = []
    manager = _manager(tmp_path, monkeypatch, probes)
    video = _download(manager, row=False)
    manager.reconcile_completed_download_rows()
    row = manager.db.episode_by_path(video.resolve())
    assert row is not None and (row.media_id, row.media_episode, row.release_episode) == (MEDIA, 9, 179)
    first = len(probes)
    manager.db.set_subtitle_ready(video.resolve(), video.with_suffix(".ja.srt"), None, origin="prepared")
    for _ in range(3):
        manager.reconcile_completed_download_rows_from_poll()
        manager.reconcile_completed_download_rows()
    row = manager.db.episode_by_path(video.resolve())
    assert row.state == "ready" and len(probes) == first


def test_the_repair_writes_nothing_when_the_row_already_says_it(tmp_path: Path, monkeypatch) -> None:
    probes: list[str] = []
    manager = _manager(tmp_path, monkeypatch, probes)
    video = _download(manager, row=True)
    item = next(d for d in manager.db.downloads() if d.media_id == MEDIA)
    manager._materialize_authoritative_download_row(item, video)
    row = manager.db.episode_by_path(video.resolve())
    assert row.state == "ready" and probes == []


# ---------------------------------------------------------------------- the identity ledger
def _ledger_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "db.sqlite")
    db.upsert_anime(LibraryAnime(media_id=MEDIA, title="Show 2nd Season", episodes=None, status="RELEASING"))
    return db


def test_the_provisional_identity_of_a_path_becomes_the_episode(tmp_path: Path) -> None:
    db = _ledger_db(tmp_path)
    resolver = IdentityResolver(db)
    video = tmp_path / "[SubsPlease] Show - 179 (1080p).mkv"
    video.write_bytes(b"video")
    resolver.record(MediaIdentity(media_id=MEDIA, media_episode=None, release_episode=179, video_path=video))
    row = resolver.record(
        MediaIdentity(media_id=MEDIA, media_episode=9, release_episode=179, video_path=video)
    )
    assert (row["canonical_id"], row["media_episode"], row["release_episode"]) == (
        f"anime:{MEDIA}:episode:9",
        9,
        179,
    )
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT canonical_id FROM media_identity_ledger WHERE video_path=?", (str(video),)
        ).fetchall()
    assert [r[0] for r in rows] == [f"anime:{MEDIA}:episode:9"]
    assert resolver.lookup(video_path=video)["media_episode"] == 9


def test_an_episode_row_of_another_file_takes_the_path(tmp_path: Path) -> None:
    db = _ledger_db(tmp_path)
    resolver = IdentityResolver(db)
    old, new = tmp_path / "old - 09.mkv", tmp_path / "new - 179.mkv"
    resolver.record(MediaIdentity(media_id=MEDIA, media_episode=9, video_path=old))
    resolver.record(MediaIdentity(media_id=MEDIA, media_episode=None, release_episode=179, video_path=new))
    resolver.record(MediaIdentity(media_id=MEDIA, media_episode=9, release_episode=179, video_path=new))
    assert resolver.lookup(video_path=new)["canonical_id"] == f"anime:{MEDIA}:episode:9"
    # A locked episode row keeps its file; the other file keeps its own row.
    resolver.lock(f"anime:{MEDIA}:episode:9")
    third = tmp_path / "third - 179.mkv"
    resolver.record(MediaIdentity(media_id=MEDIA, media_episode=None, release_episode=179, video_path=third))
    resolver.record(MediaIdentity(media_id=MEDIA, media_episode=9, release_episode=179, video_path=third))
    assert resolver.lookup(video_path=new)["canonical_id"] == f"anime:{MEDIA}:episode:9"
    assert resolver.lookup(video_path=third)["canonical_id"].startswith("local:")


# ---------------------------------------------------------------------- the cold open
def test_the_music_mark_before_the_block_moves_with_it() -> None:
    true = [12.4, 15.75, 19.1, 22.7, 27.4, 33.4, 37.4, 47.5, 62.1]
    late = 2.0
    music = (4.0 + late, 14.0 + late, "♬～")
    block = [(t + late, t + late + 2.5, f"冒頭の台詞{i}") for i, t in enumerate(true)]
    body = [(161.0 + 3.5 * k, 163.0 + 3.5 * k, f"本編の台詞{k}") for k in range(150)]
    output = [music, *block, *body]
    source = {0: (4.0, 14.0), **{1 + i: (t, t + 2.5) for i, t in enumerate(true)}}
    source.update({10 + k: (s + 9.8, e + 9.8) for k, (s, e, _t) in enumerate(body)})
    onsets = sorted([true[i] + 0.1 for i in (2, 4, 7)] + [c[0] + 0.1 for c in body])
    english = sorted([true[i] - 0.32 for i in (0, 1, 3, 5, 8)] + [c[0] - 0.32 for c in body])
    moved, info = cold_open.check_cold_open(output, onsets, None, english, source)
    assert info["applied"] is True and info["song_marks_moved"] >= 1
    shift = info["shift_seconds"]
    assert moved[0][0] == music[0] + shift and moved[0][1] <= moved[1][0] + 2.0
    assert cold_open.VERSION >= "cold-open-5" and cold_open.VERSION in pipeline_steps_version()


# ---------------------------------------------------------------------- Statistics
def test_a_held_back_prefetch_is_logged(caplog) -> None:
    cache = StatisticsCache(
        lambda: "a", idle_ok=lambda: False, background=False, logger=logging.getLogger("t")
    )
    cache.prefetch([("year", lambda: {"n": 1}), ("all", lambda: {"n": 2})])
    with caplog.at_level(logging.INFO, logger="t"):
        assert cache.run_prefetch() == []
    assert "SKIP step=statistics.prefetch reason=background_wait queued=2" in caplog.text


def test_the_stamp_reads_no_unindexed_parse_column() -> None:
    query = next(sql for sql in statistics_cache.STAMP_QUERIES if "ln_parse_cache" in sql)
    assert "created_at" not in query and "MAX(rowid)" in query
