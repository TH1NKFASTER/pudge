"""Kusuriya no Hitorigoto 3rd Season Part 2 (April 2027) went to Watching in December.

Live log 2026-12-18: the Planning discovery armed the entry for its April premiere, then
an episode-alias change ([61]) set its next search to "now". The search took
"[Erai-raws] Kusuriya no Hitorigoto 3rd Season - 01v2 [480p ...]" (episode 1 of the
separate first-part entry "Kusuriya no Hitorigoto 3rd Season") as this entry's episode 1,
and the New releases card's Watching button then put the entry in Watching and
downloaded it.
"""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

from pudge.episode_numbering import EpisodeNumbering
from pudge.manager_models import LibraryAnime, NyaaRelease
from pudge.planned_release_discovery import PlannedReleaseDiscovery, discovery_work_due
from pudge.providers import nyaa

CHAIN = ("Kusuriya no Hitorigoto", "Kusuriya no Hitorigoto 2nd Season", "Kusuriya no Hitorigoto 3rd Season")
PREMIERE = 1806674400  # 2027-04-02 14:00 UTC, AniList's episode 1


def _part_two(**changes) -> LibraryAnime:
    anime = LibraryAnime(
        media_id=200927,
        title="Kusuriya no Hitorigoto 3rd Season Part 2",
        titles=[
            "Kusuriya no Hitorigoto 3rd Season Part 2",
            "The Apothecary Diaries Season 3 Cour 2",
            "薬屋のひとりごと 第3期 第2クール",
        ],
        synonyms=["The Apothecary Diaries Season 3 Part 2", "Kusuriya no Hitorigoto 3rd Season 2nd Cour"],
        format="TV",
        episodes=12,
        media_status="NOT_YET_RELEASED",
        relations=[
            {
                "media_id": 195516,
                "title": "Kusuriya no Hitorigoto 3rd Season",
                "format": "TV",
                "episodes": 12,
                "relation_type": "PREQUEL",
                "relations": [],
            }
        ],
    )
    return replace(anime, chain_season=4, chain_titles=list(CHAIN), **changes)


def _release(title: str, *, batch: bool = False) -> NyaaRelease:
    return NyaaRelease(
        title=title,
        link="https://nyaa.example/view/1",
        torrent_url="https://nyaa.example/download/1.torrent",
        info_hash="b" * 40,
        size_text="1.3 GiB",
        size_bytes=(14 if batch else 1.3) * 1024**3,
        seeders=12,
        leechers=1,
        downloads=100,
        trusted=False,
        remake=False,
        is_batch=batch,
    )


def _score(anime: LibraryAnime, title: str, *, batch: bool = False) -> NyaaRelease:
    context = EpisodeNumbering(
        media_episode=1,
        release_episode=61,
        offset=60,
        aliases=(61,),
        prequel_titles=CHAIN,
        chain=(161645, 176301, 195516, 200927),
        source="relation_graph",
    )
    return nyaa.score_release(
        _release(title, batch=batch),
        anime,
        episode=None if batch else 1,
        batch=batch,
        trusted_groups=["Erai-raws", "SubsPlease"],
        preferred_groups=[],
        blocked_groups=[],
        preferred_resolution="1080p",
        min_seeders=1,
        target_episode_min_bytes=0,
        target_episode_max_bytes=4 * 1024**3,
        alternative_episodes=(61,),
        alternative_titles=CHAIN,
        numbering_context=context,
    )


def test_the_first_parts_episode_is_not_part_two_episode_one() -> None:
    for title in (
        "[Erai-raws] Kusuriya no Hitorigoto 3rd Season - 01v2 [480p CR WEB-DL AVC AAC][MultiSub][C61FB164]",
        "[Erai-raws] Kusuriya no Hitorigoto 3rd Season - 01 [1080p CR WEB-DL AVC AAC][MultiSub][0A1B2C3D]",
        "[SubsPlease] Kusuriya no Hitorigoto S3 - 01 (1080p) [0A1B2C3D].mkv",
        "[ToonsHub] The Apothecary Diaries S03E01 1080p CR WEB-DL AAC2.0 H.264",
        "[Erai-raws] Kusuriya no Hitorigoto 3rd Season - 01 ~ 02 [1080p][0A1B2C3D]",
    ):
        item = _score(_part_two(), title)
        assert "earlier-part" in item.reasons, title
        assert "wrong-episode" in item.reasons, title
        assert "ep=1" not in item.reasons, title


def test_a_release_of_this_part_still_matches() -> None:
    for title in (
        "[Erai-raws] Kusuriya no Hitorigoto 3rd Season Part 2 - 01 [1080p CR WEB-DL AVC AAC][MultiSub][0A1B2C3D]",
        "[Erai-raws] Kusuriya no Hitorigoto 3rd Season 2nd Cour - 01 [1080p][0A1B2C3D]",
        "[Group] Kusuriya no Hitorigoto 3rd Season Pt.2 - 01 [1080p]",
        "[ToonsHub] The Apothecary Diaries Season 3 Part 2 S03E01 1080p CR WEB-DL AAC2.0 H.264",
    ):
        item = _score(_part_two(), title)
        assert "ep=1" in item.reasons, (title, item.reasons)
        assert "earlier-part" not in item.reasons, title
    # The continuing number of the whole series is this part's (absolute alias).
    item = _score(_part_two(), "[SubsPlease] Kusuriya no Hitorigoto - 61 (1080p) [0A1B2C3D].mkv")
    assert "absolute-ep=61" in item.reasons
    assert "earlier-part" not in item.reasons


def test_the_first_parts_pack_is_not_part_two_pack() -> None:
    anime = _part_two()
    first = _score(
        anime, "[Erai-raws] Kusuriya no Hitorigoto 3rd Season - 01 ~ 12 [1080p][Batch]", batch=True
    )
    assert "earlier-part" in first.reasons
    assert not nyaa.release_is_safe_batch_candidate(anime, first, negative_titles=CHAIN)
    own = _score(
        anime, "[Erai-raws] Kusuriya no Hitorigoto 3rd Season Part 2 - 01 ~ 12 [1080p][Batch]", batch=True
    )
    assert "earlier-part" not in own.reasons
    assert own.score > first.score


def test_without_a_separate_first_part_nothing_changes() -> None:
    # One AniList entry for the whole season: no earlier part to confuse it with.
    alone = replace(
        _part_two(),
        relations=[],
        chain_titles=["Kusuriya no Hitorigoto", "Kusuriya no Hitorigoto 2nd Season"],
    )
    assert nyaa._earlier_part_names(alone, ("Kusuriya no Hitorigoto",)) == (0, [])
    # A plain sequel season is no part of an earlier entry.
    second = LibraryAnime(
        media_id=176301,
        title="Kusuriya no Hitorigoto 2nd Season",
        titles=["Kusuriya no Hitorigoto 2nd Season"],
        relations=[{"media_id": 161645, "title": "Kusuriya no Hitorigoto", "relation_type": "PREQUEL"}],
    )
    assert nyaa._earlier_part_names(second, ("Kusuriya no Hitorigoto",)) == (0, [])


def test_part_titles() -> None:
    assert nyaa._later_part("Kusuriya no Hitorigoto 3rd Season Part 2") == (
        "Kusuriya no Hitorigoto 3rd Season",
        2,
    )
    assert nyaa._later_part("The Apothecary Diaries Season 3 Cour 2") == (
        "The Apothecary Diaries Season 3",
        2,
    )
    assert nyaa._later_part("Kusuriya no Hitorigoto 3rd Season 2nd Cour") == (
        "Kusuriya no Hitorigoto 3rd Season",
        2,
    )
    assert nyaa._later_part("薬屋のひとりごと 第3期 第2クール") == ("薬屋のひとりごと 第3期", 2)
    assert nyaa._later_part("Mushoku Tensei II: Isekai Ittara Honki Dasu Part 2") == (
        "Mushoku Tensei II: Isekai Ittara Honki Dasu",
        2,
    )
    # A part that is the story's name, not a split cour, and a first part.
    assert nyaa._later_part("JoJo no Kimyou na Bouken Part 5: Ougon no Kaze") is None
    assert nyaa._later_part("Shingeki no Kyojin: The Final Season Part 1") is None
    assert nyaa._earlier_part_names(_part_two(), CHAIN) == (
        2,
        ["Kusuriya no Hitorigoto 3rd Season", "The Apothecary Diaries Season 3", "薬屋のひとりごと 第3期"],
    )


class _DB:
    def __init__(self, *anime: LibraryAnime) -> None:
        self.anime = {item.media_id: item for item in anime}
        self.state: dict[str, str] = {}

    def anime_list(self, statuses=None):
        return [item for item in self.anime.values() if statuses is None or item.status in statuses]

    def get_anime(self, media_id):
        return self.anime.get(media_id)

    def get_state(self, key, default=""):
        return self.state.get(key, default)

    def set_state(self, key, value):
        self.state[key] = value


def _discovery(tmp_path, anime: LibraryAnime):
    db = _DB(anime)
    manager = SimpleNamespace(
        db=db,
        config=SimpleNamespace(paths=SimpleNamespace(cache_dir=tmp_path), nyaa=SimpleNamespace(enabled=True)),
        search_releases=Mock(return_value=[_release("episode 1")]),
        _release_is_allowed_for_auto=Mock(return_value=True),
        _release_has_safe_episode_identity=Mock(return_value=True),
        _release_episode_context_from_graph=Mock(return_value=((61,), CHAIN)),
        logger=Mock(),
    )
    return PlannedReleaseDiscovery(manager), manager


def _planned() -> LibraryAnime:
    return replace(
        _part_two(),
        status="PLANNING",
        start_date="2027-04-02",
        next_airing_episode=1,
        next_airing_at=PREMIERE,
        list_added_at=1782155747.0,
    )


def test_an_alias_change_does_not_search_before_the_premiere(tmp_path) -> None:
    svc, manager = _discovery(tmp_path, _planned())
    december = 1797607104.0
    svc.tick(now=december)
    state = json.loads(manager.db.get_state(svc._key(200927)))
    assert state["phase"] == "armed"
    assert state["search_aliases"] == [61]
    assert state["next_check"] == PREMIERE + 900
    assert manager.search_releases.call_count == 0
    assert svc.tick(now=december + 86400)["searched"] == 0
    assert svc.offers() == []
    assert svc.tick(now=PREMIERE + 900)["found"] == 1
    assert [row["media_id"] for row in svc.offers()] == [200927]


def test_an_offer_found_before_the_premiere_waits_for_it_again(tmp_path) -> None:
    svc, manager = _discovery(tmp_path, _planned())
    found = {
        "phase": "found",
        "airing_at": 1806667200.0,
        "airing_source": "date_fallback",
        "next_check": 1797607104.485072,
        "attempts": 0,
        "search_revision": 7,
        "seen_unreleased_at": 1792004340.765974,
        "search_aliases": [61],
        "found_at": 1797607104.485072,
    }
    manager.db.set_state(svc._key(200927), json.dumps(found))
    now = 1797724000.0
    assert svc.offers() == []
    assert discovery_work_due(manager.db, now=now)
    assert svc.tick(now=now)["searched"] == 0
    state = json.loads(manager.db.get_state(svc._key(200927)))
    assert state["phase"] == "armed"
    assert state["airing_at"] == PREMIERE
    assert state["next_check"] == PREMIERE + 900
    assert state["search_aliases"] == [61]
    assert state["seen_unreleased_at"] == found["seen_unreleased_at"]
    assert not discovery_work_due(manager.db, now=now)
    logged = " ".join(str(call.args[0]) for call in manager.logger.info.call_args_list)
    assert "reason=found_before_premiere" in logged
    # An older version's early search time is moved to the premiere, too.
    manager.db.set_state(svc._key(200927), json.dumps({**state, "next_check": now - 60, "attempts": 3}))
    assert svc.tick(now=now)["searched"] == 0
    assert json.loads(manager.db.get_state(svc._key(200927)))["next_check"] == PREMIERE + 900
    assert manager.search_releases.call_count == 0


def test_an_offer_found_after_the_premiere_stays(tmp_path) -> None:
    svc, manager = _discovery(tmp_path, _planned())
    svc.tick(now=PREMIERE - 3600)
    assert svc.tick(now=PREMIERE + 900)["found"] == 1
    assert [row["media_id"] for row in svc.offers()] == [200927]
    assert svc.tick(now=PREMIERE + 7200)["armed"] == 0
    assert json.loads(manager.db.get_state(svc._key(200927)))["phase"] == "found"
