"""Episodes watched and list changes made while AniList is away end as if it had answered.

The queue sent every status first: a title dropped after three more episodes had them refused by
AniList (its progress stayed three behind), one paused after an episode went back to Watching, and
a title started and dropped during the same outage kept no episode at all. Meanwhile a title
started from Planning stayed under Planning (its next episodes were not downloaded) and a finished
one was not Completed. Invented data only.
"""

from __future__ import annotations

import json
import logging
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_iphone_media import _api
from test_web_app import make_api

from pudge import anilist_tracking as tr
from pudge import cli
from pudge.config import AppConfig
from pudge.database import Database
from pudge.iphone_service import IPhoneService
from pudge.manager_models import LibraryAnime, LibraryEpisode
from pudge.providers import anilist as provider

LOG = logging.getLogger("test")
TITLE, TOTAL = 5, 6
_REAL_CLIENT = provider.AniListClient


class _AniList:
    """One title's list entry as AniList keeps it. ``away``: "all" requests fail, or "changes"."""

    def __init__(self, status: str | None = None, progress: int = 0) -> None:
        self.entry = {"id": 50, "status": status, "progress": progress, "score": 0} if status else None
        self.away = ""

    def client(self, *_args, **_kwargs):
        server = self

        class Client(_REAL_CLIENT):
            def __init__(self) -> None:
                self.last_list_media, self.last_list_incomplete = {}, False

            def close(self) -> None:
                pass

            def _post(self, query, variables, *_args, **_kwargs):
                changes = "mutation" in query
                if server.away == "all" or (server.away and changes):
                    raise provider.AniListHTTPError("away", status_code=503)
                if "DeleteMediaListEntry" in query:
                    server.entry = None
                    return {"DeleteMediaListEntry": {"deleted": True}}
                if changes:
                    entry = dict(server.entry or {"id": 50, "status": "CURRENT", "progress": 0, "score": 0})
                    for name in ("status", "progress"):
                        if variables.get(name) is not None:
                            entry[name] = variables[name]
                    server.entry = entry
                    return {"SaveMediaListEntry": dict(entry)}
                entry = dict(server.entry) if server.entry else None
                return {"Media": {"id": TITLE, "episodes": TOTAL, "mediaListEntry": entry}}

            def library_compact(self):
                if server.away == "all":
                    raise provider.AniListHTTPError("away", status_code=503)
                self.last_list_entries = {99: {"status": "COMPLETED", "progress": 1, "episodes": 1}}
                if server.entry is None:
                    return []
                entry = {key: server.entry[key] for key in ("status", "progress")}
                self.last_list_entries[TITLE] = {**entry, "episodes": TOTAL}
                listed = LibraryAnime(TITLE, "Invented", episodes=TOTAL, format="TV", **entry)
                return [listed] if entry["status"] in ("CURRENT", "PLANNING") else []

        return Client()

    @property
    def now(self) -> tuple[str, int] | None:
        return (self.entry["status"], self.entry["progress"]) if self.entry else None


def _options(**values) -> AppConfig:
    config = AppConfig()
    for name, value in values.items():
        setattr(config.anilist, name, value)
    return config


def _watched(db: Database, *episodes: int) -> None:
    for episode in episodes:
        tr.queue_pending_progress(
            db, media_id=TITLE, episode=episode, total_episodes=TOTAL, video=f"/{episode}.mkv"
        )


@pytest.fixture
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "db.sqlite3")


def _flush(db: Database, server: _AniList, **options) -> None:
    tr.flush_pending(db, server.client(), _options(**options), LOG)
    assert tr.pending_progress(db) == [] and tr.pending_statuses(db) == {}


@pytest.mark.parametrize("status", ["DROPPED", "PAUSED", "PLANNING"])
def test_a_status_chosen_after_the_episodes_goes_after_them(db, status) -> None:
    server = _AniList("CURRENT", 1)
    _watched(db, 2, 3, 4)
    tr.queue_pending_status(db, TITLE, status, previous="CURRENT")
    _flush(db, server)
    assert server.now == (status, 4)


def test_a_title_started_and_dropped_during_one_outage_keeps_its_episodes(db) -> None:
    server = _AniList()
    tr.queue_pending_status(db, TITLE, "CURRENT", previous="")
    _watched(db, 1, 2)
    tr.queue_pending_status(db, TITLE, "DROPPED", previous="CURRENT")
    assert tr.pending_statuses(db) == {TITLE: "DROPPED"}
    _flush(db, server, add_if_missing=False)
    assert server.now == ("DROPPED", 2)


def test_a_status_chosen_after_the_final_episode_is_no_change_of_anilist(db) -> None:
    """The episodes make the entry Completed: the click queued over Watching was dropped then."""
    server = _AniList("CURRENT", 4)
    _watched(db, 5, 6)
    tr.queue_pending_status(db, TITLE, "REPEATING", previous="CURRENT")
    _flush(db, server)
    assert server.now == ("REPEATING", 6)


def test_the_status_waits_when_the_episodes_before_it_cannot_be_sent(db) -> None:
    server = _AniList("CURRENT", 1)
    server.away = "changes"
    _watched(db, 2)
    tr.queue_pending_status(db, TITLE, "PAUSED", previous="CURRENT")
    with pytest.raises(provider.AniListError):
        tr.flush_pending(db, server.client(), _options(), LOG)
    assert len(tr.pending_progress(db)) == 1 and tr.pending_statuses(db) == {TITLE: "PAUSED"}
    server.away = ""
    _flush(db, server)
    assert server.now == ("PAUSED", 2)


def test_back_to_watching_after_an_episode_is_still_a_change(db) -> None:
    server = _AniList("PLANNING", 0)
    _watched(db, 1)
    tr.queue_pending_status(db, TITLE, "PLANNING", previous="PLANNING")
    _flush(db, server)
    assert server.now == ("PLANNING", 1)


def test_an_entry_that_cannot_be_removed_ends_the_pass(db) -> None:
    """A row of the queue under another name than its episode: sent once per refresh, not for ever."""
    server = _AniList("CURRENT", 1)
    _watched(db, 2)
    queue = json.loads(db.get_state(tr.PENDING_PROGRESS_KEY))
    db.set_state(tr.PENDING_PROGRESS_KEY, json.dumps({"other": queue[f"{TITLE}:2"]}))
    tr.flush_pending(db, server.client(), _options(), LOG)
    assert server.now == ("CURRENT", 2)


# ------------------------------------------------- the window, mpv and the phone


@pytest.fixture
def mac(tmp_path: Path, monkeypatch):
    server = _AniList("CURRENT", 1)
    for module in ("pudge.providers.anilist", "pudge.cli", "pudge.web_app", "pudge.manager"):
        monkeypatch.setattr(f"{module}.AniListClient", server.client)
    api = make_api(tmp_path)
    api.config.anilist.enabled, api.config.anilist.access_token = True, "t"
    monkeypatch.setattr(api, "get_state", lambda *_a, **_k: {})
    monkeypatch.setattr(api, "_refresh_anilist_after_mutation", lambda: ({}, ""))
    db = api.manager.db
    videos = {}
    for episode in range(1, TOTAL + 1):
        videos[episode] = tmp_path / "library" / f"Invented - {episode:02d}.mkv"
        videos[episode].parent.mkdir(parents=True, exist_ok=True)
        videos[episode].write_bytes(b"v")
        db.upsert_episode(LibraryEpisode(TITLE, "Invented", episode, videos[episode], state="ready"))

    def listed(status: str, progress: int) -> None:
        server.entry = {"id": 50, "status": status, "progress": progress, "score": 0}
        db.upsert_anime(
            LibraryAnime(TITLE, "Invented", status=status, progress=progress, episodes=TOTAL, format="TV")
        )

    def mpv(episode: int) -> None:
        db.record_playback(videos[episode], 1400, 1440, 1400)
        tracking = tmp_path / "tracking.json"
        payload = tr.TrackingPayload(str(videos[episode]), "Invented", TITLE, episode, TOTAL, 0.9, "k")
        tracking.write_text(json.dumps({name: getattr(payload, name) for name in payload.__slots__}))
        args = Namespace(
            tracking_file=tracking, anilist_action="update", manual=False, part=0, anilist_id=None
        )
        assert cli._run_anilist_action(args, api.config) == 0

    phone = IPhoneService(db, tmp_path / "mobile")
    phone.api = _api(manager=SimpleNamespace(db=db), config=api.config)

    def watched_on_the_phone(episode: int) -> None:
        with db.connect() as conn:
            row = conn.execute("SELECT id FROM episodes WHERE episode=?", (episode,)).fetchone()
        assert phone.media.episode_watched(row["id"], {"duration": 1440, "activeSeconds": 1400})["ok"]

    listed("CURRENT", 1)
    return SimpleNamespace(
        api=api, db=db, server=server, listed=listed, watch={"mpv": mpv, "phone": watched_on_the_phone}
    )


def _shown(mac) -> tuple[str, int]:
    anime = mac.db.get_anime(TITLE)
    return anime.status, anime.progress


@pytest.mark.parametrize("where", ["mpv", "phone"])
@pytest.mark.parametrize(
    ("status", "progress", "episode", "expected"),
    [("PLANNING", 0, 1, "CURRENT"), ("CURRENT", 5, 6, "COMPLETED"), ("PAUSED", 2, 3, "CURRENT")],
)
def test_the_library_shows_the_status_anilist_will_give(
    mac, where, status, progress, episode, expected
) -> None:
    mac.listed(status, progress)
    mac.server.away = "all"
    mac.watch[where](episode)
    assert _shown(mac) == (expected, episode)
    # Its list is read again but takes no change: what is queued still stands over the list.
    mac.server.away = "changes"
    mac.api.manager.sync_anilist()
    assert _shown(mac) == (expected, episode) and mac.server.now == (status, progress)
    mac.server.away = ""
    mac.api.manager.sync_anilist()
    assert _shown(mac) == mac.server.now == (expected, episode)
    assert tr.pending_progress(mac.db) == []


@pytest.mark.parametrize("where", ["mpv", "phone"])
def test_what_waits_for_a_title_goes_before_a_new_change_of_it(mac, where) -> None:
    mac.server.away = "all"
    mac.watch[where](2)
    mac.server.away = ""
    mac.api.drop_anime(TITLE)  # before the next refresh sends the episode
    assert mac.server.now == ("DROPPED", 2) and tr.pending_progress(mac.db) == []
    mac.server.away = "all"
    mac.api.set_anime_watching(TITLE)
    mac.server.away = ""
    mac.watch[where](3)
    assert mac.server.now == ("CURRENT", 3) and tr.pending_statuses(mac.db) == {}


def test_a_movie_counted_while_the_list_is_on_its_way_stays_counted(mac, tmp_path) -> None:
    mac.db.upsert_anime(LibraryAnime(8, "Movie", status="CURRENT", progress=0, episodes=1, format="MOVIE"))
    video = tmp_path / "library" / "Movie.mkv"
    video.write_bytes(b"v")
    mac.db.upsert_episode(LibraryEpisode(8, "Movie", None, video, state="ready"))
    mac.db.schedule_cleanup(video, 24, media_id=8, episode=1)
    assert mac.db.episodes_watched_since(0) == {8: 1}
