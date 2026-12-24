"""The Mac's Home and the phone's Watch list offer the same titles to be watched.

Found with random libraries put to both:
* A title AniList has not released yet (a file matched to it by mistake) was hidden on Home but
  offered on the phone.
* A title dropped on AniList itself had two cards on Home: Dropped and Completed & ready.
* A file with two episodes of a title watched to its end was "episode 3" instead of 2-3.
* A title watched without Japanese subtitles (chosen on the Mac) was not on the phone at all;
  on Home its watched file stayed "ready" beside its Recently watched card.
Invented data only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pudge.iphone_service import IPhoneService
from pudge.manager_models import LibraryAnime, LibraryEpisode
from test_fix_home_movie_download import _api

MEDIA = 501


def _library(tmp_path: Path, *, files, state: str = "ready", required: bool = True, **anime):
    api = _api(tmp_path)
    service = IPhoneService(api.manager.db, tmp_path / "mobile")
    service.api = api
    api.manager.set_japanese_subtitles_required(MEDIA, required)
    fields = {"status": "CURRENT", "progress": 0, "episodes": 12, "format": "TV", "media_status": "FINISHED"}
    api.manager.db.upsert_anime(LibraryAnime(media_id=MEDIA, title="Invented", **{**fields, **anime}))
    for first, last in files:
        video = tmp_path / "library" / "Invented" / f"Invented - {first}-{last}.mkv"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"video")
        subtitle = video.with_suffix(".ja.srt")
        subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n", encoding="utf-8")
        api.manager.db.upsert_episode(
            LibraryEpisode(
                media_id=MEDIA,
                title="Invented",
                episode=first,
                media_episode_end=last if last != first else None,
                video_path=video,
                subtitle_path=subtitle if state == "ready" else None,
                state=state,
            )
        )
    home = json.loads(json.dumps(api.get_state()["home"], default=str))
    cards = {
        key: card
        for key, rows in home.items()
        if isinstance(rows, list)
        for card in rows
        if isinstance(card, dict) and card.get("media_id") == MEDIA
    }
    phone = [
        (item["number"], item.get("numberEnd", item["number"]))
        for group in service.media.anime()["items"]
        for item in group["episodes"]
    ]
    return cards, phone, service.media


@pytest.mark.parametrize(
    "anime", [{"media_status": "NOT_YET_RELEASED"}, {"media_status": "", "start_date": "2999-01-01"}]
)
def test_a_title_not_released_yet_is_offered_nowhere(tmp_path: Path, anime) -> None:
    assert _library(tmp_path, files=[(1, 1)], **anime)[:2] == ({}, [])


def test_a_dropped_title_has_one_card(tmp_path: Path) -> None:
    cards, phone, _media = _library(tmp_path, files=[(1, 1), (2, 2)], status="DROPPED")
    assert list(cards) == ["dropped"] and phone == []


def test_a_two_episode_file_of_a_finished_title_is_both_again(tmp_path: Path) -> None:
    cards, phone, _media = _library(tmp_path, files=[(2, 3), (4, 4)], status="COMPLETED", progress=12)
    card = cards["completed_ready"]
    assert card["ready_episodes"] == [2, 3, 4]
    assert (card["local"]["episode"], card["local"]["episode_end"]) == (2, 3)
    assert phone == [(2, 3), (4, 4)]


def test_the_counted_first_half_stays_hidden_while_the_title_is_watched(tmp_path: Path) -> None:
    cards, phone, _media = _library(tmp_path, files=[(2, 3), (4, 4)], progress=2)
    assert cards["completed_ready"]["ready_episodes"] == [3, 4]
    assert phone == [(2, 3), (4, 4)]


def test_a_title_watched_without_subtitles_is_on_the_phone_too(tmp_path: Path) -> None:
    movie = {"format": "MOVIE", "episodes": 1, "status": "PLANNING"}
    cards, phone, media = _library(
        tmp_path / "a", files=[(None, None)], state="local", required=False, **movie
    )
    assert list(cards) == ["completed_ready"] and phone == [(1, 1)]
    (group,) = media.anime()["items"]
    assert media.episode_subtitles(group["episodes"][0]["id"]) == {"schema": 1, "tokenized": True, "cues": []}

    cards, phone, _media = _library(tmp_path / "b", files=[(None, None)], state="local", **movie)
    assert list(cards) == ["waiting"] and phone == []


def test_its_watched_file_is_not_ready_any_more(tmp_path: Path) -> None:
    cards, phone, _media = _library(
        tmp_path,
        files=[(1, 1)],
        state="watched",
        required=False,
        status="COMPLETED",
        progress=1,
        episodes=1,
    )
    assert "completed_ready" not in cards and phone == []


@pytest.mark.parametrize("progress,offered", [(0, [(0, 0), (1, 1)]), (1, [])])
def test_an_episode_zero_is_offered_until_the_title_is_begun(tmp_path: Path, progress, offered) -> None:
    cards, phone, _media = _library(tmp_path, files=[(0, 0), (1, 1)], progress=progress)
    assert phone == offered
    assert ("completed_ready" in cards) is bool(offered)


def test_the_phones_list_opens_the_library_once(tmp_path: Path, monkeypatch) -> None:
    """A hundred episodes took over a second: some twenty connections and the reader's settings
    read again for each of them."""
    _cards, phone, media = _library(tmp_path, files=[(number, number) for number in range(1, 13)])
    opened, asked = [], []
    db = media.service.db
    real_open, real_namespace = db._open_connection, media._study_namespace
    monkeypatch.setattr(db, "_open_connection", lambda *a, **k: opened.append(1) or real_open(*a, **k))
    monkeypatch.setattr(media, "_study_namespace", lambda: asked.append(1) or real_namespace())
    (group,) = media.anime()["items"]
    assert len(group["episodes"]) == len(phone) == 12
    assert len(asked) == 1
    assert len(opened) < 12
