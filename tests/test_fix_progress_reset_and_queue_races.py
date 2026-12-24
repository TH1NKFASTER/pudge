"""Audit of 0.8.2 (P1): data lost to an older change arriving last.

- A download taken for stalled because qBittorrent did not answer its status was deleted with
  its files once another release won; one that started moving during the race was deleted too.
- Resetting a title's progress left its episodes queued for AniList (sent later, they marked
  the episode watched again and scheduled its file for deletion) and the parts watched across
  devices (the first minute of a rewatch counted with them as the whole episode). A place the
  phone read before the reset brought the old place and parts back.
- Sending a queued AniList status or score removed a newer one queued while it was on its way;
  a newer status then had a stale "previous" and was dropped as changed on anilist.co.
- A place from the phone written over a newer one mpv saved between the check and the write.
"""

from __future__ import annotations

import logging
import time
from types import SimpleNamespace

import pytest

import test_v073_torrent_race as race
from pudge import anilist_tracking as queue
from pudge import watch_coverage as wc
from pudge.config import AppConfig
from pudge.database import Database
from pudge.iphone_media import IPhoneMedia
from pudge.manager_models import LibraryAnime, LibraryEpisode
from pudge.providers.qbittorrent import QBittorrentError

LOG = logging.getLogger("test")


@pytest.fixture
def sample(tmp_path):
    db = Database(tmp_path / "library.sqlite3")
    video = tmp_path / "Show - 01.mkv"
    sub = tmp_path / "Show - 01.srt"
    video.write_bytes(b"video")
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n", encoding="utf-8")
    db.upsert_anime(LibraryAnime(media_id=1, title="Show", status="CURRENT", progress=0))
    db.upsert_anime(LibraryAnime(media_id=2, title="Other", status="CURRENT", progress=0))
    db.upsert_episode(LibraryEpisode(1, "Show", 1, video, subtitle_path=sub, state="ready"))
    media = IPhoneMedia(SimpleNamespace(db=db, root=tmp_path))
    with db.connect() as conn:
        episode_id = conn.execute("SELECT id FROM episodes").fetchone()[0]
    return db, video, media, episode_id


def _counted(*_args, **_kwargs):
    return {"updated": True, "status": "CURRENT", "progress": 1}


# --------------------------------------------------------------------- qBittorrent replacement


class _Qbt(race.FakeQbt):
    """qBittorrent with an earlier download "old" of the same request; its answers in turn."""

    def __init__(self, live, old_answers) -> None:
        super().__init__(live)
        self.old_answers = list(old_answers)

    def lookup_torrent(self, torrent_hash: str):
        if torrent_hash != "old":
            return self.torrent_status(torrent_hash)
        if "old" in self.deleted:
            return None
        answer = self.old_answers.pop(0) if len(self.old_answers) > 1 else self.old_answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


STALLED = {"dlspeed": 0, "downloaded": 0, "progress": 0.0}
MOVING = {"dlspeed": 4096, "downloaded": 1024 * 1024, "progress": 0.004}


def _race(tmp_path, monkeypatch, qbt):
    clock = race.Clock()
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    monkeypatch.setattr(time, "sleep", clock.sleep)
    manager = race.manager(tmp_path, qbt)
    monkeypatch.setattr(manager, "_ensure_download_space", lambda *a, **k: None)
    old = SimpleNamespace(torrent_hash="old", progress=0.0, is_batch=True, name="old")
    monkeypatch.setattr(manager, "_existing_download_for_request", lambda *a, **k: old)
    return manager._race_add_candidates(
        race.ANIME.media_id,
        [race.release("best", 300, "best"), race.release("second", 250, "second")],
        episode=None,
        batch=True,
        fast_seconds=10,
        total_seconds=20,
        poll_seconds=2,
    )


def test_unanswered_status_keeps_the_earlier_download_and_its_files(tmp_path, monkeypatch):
    qbt = _Qbt({"best"}, [QBittorrentError("temporary outage")])
    assert _race(tmp_path, monkeypatch, qbt) is None  # the race waits for qBittorrent
    assert qbt.deleted == [] and qbt.added == []


def test_a_download_that_moved_during_the_race_is_kept(tmp_path, monkeypatch):
    qbt = _Qbt({"best"}, [STALLED, MOVING])
    assert _race(tmp_path, monkeypatch, qbt).info_hash == "best"
    assert "old" not in qbt.deleted


def test_no_answer_right_before_the_delete_keeps_it_too(tmp_path, monkeypatch):
    qbt = _Qbt({"best"}, [STALLED, QBittorrentError("gone away")])
    assert _race(tmp_path, monkeypatch, qbt).info_hash == "best"
    assert "old" not in qbt.deleted


def test_a_download_still_stalled_is_replaced_as_before(tmp_path, monkeypatch):
    qbt = _Qbt({"best"}, [STALLED])
    assert _race(tmp_path, monkeypatch, qbt).info_hash == "best"
    assert qbt.deleted == ["old"]


# --------------------------------------------------------------------- progress reset


def test_reset_takes_back_the_episodes_queued_for_anilist(sample):
    db, video, _media, _episode_id = sample
    queue.queue_pending_progress(db, media_id=1, episode=1, total_episodes=12, video=str(video))
    queue.queue_pending_progress(db, media_id=2, episode=3, total_episodes=12, video="/other.mkv")
    db.reset_anime_progress(1)
    assert [(item["media_id"], item["episode"]) for item in queue.pending_progress(db)] == [(2, 3)]
    sent = []
    client = SimpleNamespace(
        update_progress=lambda mid, episode, *a, **k: sent.append((mid, episode)) or _counted()
    )
    queue.flush_pending(db, client, AppConfig(), LOG)
    row = db.episode_by_path(video)
    assert sent == [(2, 3)] and row.state == "ready" and row.delete_after is None


def test_a_watch_after_the_reset_is_queued_and_counted(sample):
    db, video, _media, _episode_id = sample
    db.reset_anime_progress(1)
    queue.queue_pending_progress(db, media_id=1, episode=1, total_episodes=12, video=str(video))
    queue.flush_pending(db, SimpleNamespace(update_progress=_counted), AppConfig(), LOG)
    row = db.episode_by_path(video)
    assert row.state == "watched" and row.delete_after is not None


def test_reset_while_the_queued_episode_is_on_its_way_marks_nothing(sample):
    db, video, _media, _episode_id = sample
    queue.queue_pending_progress(db, media_id=1, episode=1, total_episodes=12, video=str(video))

    def answered_after_a_reset(*args, **kwargs):
        db.reset_anime_progress(1)
        return _counted()

    queue.flush_pending(db, SimpleNamespace(update_progress=answered_after_a_reset), AppConfig(), LOG)
    row = db.episode_by_path(video)
    assert row.state == "ready" and row.delete_after is None and queue.pending_progress(db) == []


def test_reset_forgets_the_parts_watched_across_devices(sample):
    db, video, media, episode_id = sample
    db.record_playback(video, 600, 1000, active_seconds=600)
    wc.record(db, video, [(0, 600)], duration=1000)
    assert db.reset_anime_progress(1) == 1
    calls = []
    media.episode_watched = lambda _id, data: calls.append(data) or {"ok": True}
    assert media._add_watched_parts(episode_id, 1000, 1000, [[940, 1000]]) is False
    assert calls == [] and wc.load(db, video)["intervals"] == [(940.0, 1000.0)]


def test_a_place_the_phone_read_before_the_reset_does_not_come_back(sample):
    db, video, media, episode_id = sample
    read_there = time.time() - 30
    db.reset_anime_progress(1)
    late = {"seconds": 610, "duration": 1000, "observedAt": read_there, "ranges": [[0, 610], [900, 1000]]}
    assert media.episode_position(episode_id, late) == {"ok": True, "kept": "newer"}
    row = db.episode_by_path(video)
    assert row.playback_position is None and row.state == "ready"
    assert wc.load(db, video)["intervals"] == []
    assert media.episode_position(
        episode_id, {"seconds": 50, "duration": 1000, "observedAt": time.time()}
    ) == {"ok": True}
    assert db.episode_by_path(video).playback_position == 50


def test_a_watch_from_before_the_reset_does_not_count(sample):
    db, video, media, episode_id = sample
    assert db.anime_progress_resets() == {}
    db.set_state(f"double_episode_part_one:{video}", "900.0")
    before = time.time() - 30
    db.reset_anime_progress(1)
    assert db.get_state(f"double_episode_part_one:{video}", "") == ""
    resets = db.anime_progress_resets()
    assert list(resets) == [1] and before < resets[1] <= time.time()
    late = {"duration": 1000, "activeSeconds": 1000, "observedAt": before, "sentAt": time.time()}
    media.service.api = SimpleNamespace()
    assert media.episode_watched(episode_id, late)["outcome"] == "reset"
    assert db.episode_by_path(video).state == "ready"


# --------------------------------------------------------------------- queued status and score


def test_a_score_given_while_the_queued_one_is_sent_stays_queued(sample):
    db, *_ = sample
    queue.queue_pending_score(db, 1, 6)

    def send(media_id, score):
        assert score == 6
        queue.queue_pending_score(db, media_id, 9)

    assert queue.flush_pending(db, SimpleNamespace(set_score=send), AppConfig(), LOG) == 1
    assert queue.pending_scores(db) == {1: 9}


def test_the_same_score_given_again_meanwhile_is_not_sent_twice(sample):
    db, *_ = sample
    queue.queue_pending_score(db, 1, 6)
    queue.flush_pending(
        db, SimpleNamespace(set_score=lambda m, s: queue.queue_pending_score(db, m, 6)), AppConfig(), LOG
    )
    assert queue.pending_scores(db) == {}


def test_a_score_set_directly_while_a_queued_one_is_sent_goes_again_after_it(sample):
    db, *_ = sample
    queue.queue_pending_score(db, 1, 6)
    again = SimpleNamespace(set_score=lambda m, s: queue.clear_pending_score(db, m, reached=8.0))
    queue.flush_pending(db, again, AppConfig(), LOG)
    assert queue.pending_scores(db) == {1: 8.0}


class _AniList:
    """List statuses as AniList keeps them; ``during`` runs while one is being saved."""

    def __init__(self, statuses, during=None) -> None:
        self.statuses = dict(statuses)
        self.during = during
        self.saved: list[tuple[int, str]] = []

    def list_entry(self, media_id):
        status = self.statuses.get(media_id)
        return {"status": status} if status else None

    def set_list_status(self, media_id, status):
        if self.during is not None:
            during, self.during = self.during, None
            during(media_id)
        self.saved.append((media_id, status))
        self.statuses[media_id] = status


def test_a_status_set_while_the_queued_one_is_sent_goes_after_it(sample):
    db, *_ = sample
    queue.queue_pending_status(db, 1, "PAUSED")
    anilist = _AniList({}, during=lambda media_id: queue.queue_pending_status(db, media_id, "DROPPED"))
    assert queue.flush_pending(db, anilist, AppConfig(), LOG) == 2
    assert anilist.saved == [(1, "PAUSED"), (1, "DROPPED")] and queue.pending_statuses(db) == {}


def test_the_newer_status_is_sent_over_the_one_that_landed_first(sample):
    db, *_ = sample
    queue.queue_pending_status(db, 1, "PAUSED", previous="CURRENT")
    anilist = _AniList(
        {1: "CURRENT"},
        during=lambda media_id: queue.queue_pending_status(db, media_id, "DROPPED", previous="PAUSED"),
    )
    queue.flush_pending(db, anilist, AppConfig(), LOG)  # AniList has PAUSED then: no conflict
    assert anilist.saved == [(1, "PAUSED"), (1, "DROPPED")] and queue.pending_statuses(db) == {}


def test_going_back_while_the_change_is_sent_is_sent_after_it(sample):
    db, *_ = sample
    queue.queue_pending_status(db, 1, "PAUSED", previous="CURRENT")
    anilist = _AniList(
        {1: "CURRENT"},
        during=lambda media_id: queue.queue_pending_status(db, media_id, "CURRENT", previous="PAUSED"),
    )
    queue.flush_pending(db, anilist, AppConfig(), LOG)
    assert anilist.saved == [(1, "PAUSED"), (1, "CURRENT")] and queue.pending_statuses(db) == {}


def test_a_status_set_directly_while_a_queued_one_is_sent_goes_again_after_it(sample):
    db, *_ = sample
    queue.queue_pending_status(db, 1, "PAUSED", previous="CURRENT")
    anilist = _AniList(
        {1: "CURRENT"},
        during=lambda media_id: queue.clear_pending_status(db, media_id, reached="DROPPED"),
    )
    queue.flush_pending(db, anilist, AppConfig(), LOG)
    assert anilist.statuses[1] == "DROPPED" and queue.pending_statuses(db) == {}


def test_without_a_send_in_progress_going_back_still_cancels(sample):
    db, *_ = sample
    queue.queue_pending_status(db, 1, "PAUSED", previous="CURRENT")
    queue.queue_pending_status(db, 1, "CURRENT", previous="PAUSED")
    queue.clear_pending_score(db, 1, reached=7.0)
    assert queue.pending_statuses(db) == {} and queue.pending_scores(db) == {}


# --------------------------------------------------------------------- phone place against mpv


def test_mpv_saving_between_the_check_and_the_write_keeps_its_newer_place(sample, monkeypatch):
    db, video, media, episode_id = sample
    check = media._stale_position

    def mpv_saves_meanwhile(*args):
        result = check(*args)
        db.record_playback(video, 700, 1000, active_seconds=10)
        return result

    monkeypatch.setattr(media, "_stale_position", mpv_saves_meanwhile)
    monkeypatch.setattr(media, "_warm_finale", lambda *a: None)
    answer = media.episode_position(
        episode_id, {"seconds": 100, "duration": 1000, "observedAt": time.time() - 60}
    )
    assert answer == {"ok": True, "kept": "newer"}
    assert db.episode_by_path(video).playback_position == 700
