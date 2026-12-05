"""A numbered later season continues the numbering of its long-running prequel.

"Black Clover 2nd Season" follows the 170 episodes of "Black Clover", and Jimaku's only
upload for it numbers on ("[NanakoRaws] Black Clover S2 - 178" is the 2nd Season's
episode 8). The relation walk stopped at any counted prequel over max(100, 4 x the
entry's episodes) — meant for e.g. the original BLEACH (366) before Thousand-Year Blood
War — so the offset came out 0, the Jimaku file's 178 was not an alias of episode 8, and
no subtitles were found. A prequel past that cap is now counted when the entry's title is
a numbered later season of it; BLEACH still stops. The resolver version moves to 5 so a
cached "offset 0" of the old walk is asked again.
"""

from __future__ import annotations

import json
import time

from pudge import episode_numbering as en
from pudge.filename import continues_as_numbered_season, later_season_base
from pudge.models import AniListAnime
from pudge.providers.anilist import AniListClient


def _anime(
    media_id: int, title: str, episodes: int | None, fmt: str = "TV", year: int = 2026
) -> AniListAnime:
    return AniListAnime(
        id=media_id,
        titles=[title],
        synonyms=[],
        season_year=year,
        episodes=episodes,
        format=fmt,
    )


def _client(media: dict[int, AniListAnime], relations: dict[int, list]) -> AniListClient:
    client = object.__new__(AniListClient)
    client.get_anime_with_relations = lambda media_id: (media[media_id], relations[media_id])  # type: ignore[method-assign]
    return client


def test_a_numbered_later_season_names_the_work_it_continues() -> None:
    assert later_season_base("Black Clover 2nd Season") == "black clover"
    assert later_season_base("Re:Zero kara Hajimeru Isekai Seikatsu Season 2") == later_season_base(
        "Re:Zero kara Hajimeru Isekai Seikatsu 2nd Season"
    )
    assert later_season_base("Dr. Stone S2") == "dr stone"
    for title in (
        "Black Clover",
        "Example Season 1",
        "BLEACH: Sennen Kessen-hen",
        "Major 2nd",
        "Steel Ball Run - 3rd STAGE",
    ):
        assert later_season_base(title) == "", title
    assert continues_as_numbered_season(["Black Clover 2nd Season"], ["Black Clover"])
    assert not continues_as_numbered_season(["BLEACH: Sennen Kessen-hen"], ["BLEACH"])
    assert not continues_as_numbered_season(["Black Clover 2nd Season"], ["Black Bullet"])


def test_the_live_walk_counts_the_long_prequel_of_a_numbered_season() -> None:
    first = _anime(97940, "Black Clover", 170, year=2017)
    second = _anime(195604, "Black Clover 2nd Season", None)
    client = _client({first.id: first, second.id: second}, {second.id: [("PREQUEL", first)], first.id: []})

    absolute, chain = AniListClient.absolute_episode_number(client, second, 8)

    assert absolute == 178
    assert [item.id for item in chain] == [97940, 195604]


def test_the_live_walk_counts_it_across_a_movie_between_them() -> None:
    first = _anime(97940, "Black Clover", 170, year=2017)
    movie = _anime(116674, "Black Clover: Mahou Tei no Ken", 1, fmt="MOVIE", year=2023)
    second = _anime(195604, "Black Clover 2nd Season", None)
    client = _client(
        {first.id: first, movie.id: movie, second.id: second},
        {second.id: [("PREQUEL", movie)], movie.id: [("PREQUEL", first)], first.id: []},
    )

    absolute, chain = AniListClient.absolute_episode_number(client, second, 8)

    assert absolute == 178
    assert [item.id for item in chain] == [97940, 116674, 195604]


def test_bleach_still_stops_before_the_long_running_original() -> None:
    original = _anime(1, "BLEACH", 366, year=2004)
    tybw = _anime(2, "BLEACH: Sennen Kessen-hen", 13, year=2022)
    client = _client({1: original, 2: tybw}, {2: [("PREQUEL", original)], 1: []})

    absolute, chain = AniListClient.absolute_episode_number(client, tybw, 3)

    assert absolute == 3
    assert [item.id for item in chain] == [2]


def test_the_relation_graph_counts_it_too() -> None:
    graph = {
        "root_id": 195604,
        "nodes": [
            {
                "media_id": 97940,
                "title": "Black Clover",
                "format": "TV",
                "episodes": 170,
                "start_date": "2017-10-03",
            },
            {
                "media_id": 195604,
                "title": "Black Clover 2nd Season",
                "format": "TV",
                "episodes": None,
                "start_date": "2026-10-06",
            },
        ],
        "edges": [{"source": 97940, "target": 195604, "relation_type": "SEQUEL"}],
    }
    second = _anime(195604, "Black Clover 2nd Season", None)

    result = en.episode_numbering_from_graph(graph, second, 8)

    assert result is not None
    assert (result.offset, result.release_episode, result.aliases) == (170, 178, (178,))
    assert result.prequel_titles == ("Black Clover",)

    bleach = {
        "root_id": 2,
        "nodes": [
            {"media_id": 1, "title": "BLEACH", "format": "TV", "episodes": 366, "start_date": "2004-10-05"},
            {
                "media_id": 2,
                "title": "BLEACH: Sennen Kessen-hen",
                "format": "TV",
                "episodes": 13,
                "start_date": "2022-10-11",
            },
        ],
        "edges": [{"source": 1, "target": 2, "relation_type": "SEQUEL"}],
    }
    tybw = en.episode_numbering_from_graph(bleach, _anime(2, "BLEACH: Sennen Kessen-hen", 13), 3)
    assert tybw is not None and tybw.offset == 0


def test_an_offset_0_cached_by_the_old_walk_is_asked_again(tmp_path) -> None:
    assert en.RESOLVER_VERSION == 5
    path = tmp_path / "anilist-release-numbering" / "195604.json"
    path.parent.mkdir(parents=True)
    payload = {
        "media_id": 195604,
        "offset": 0,
        "chain": [195604],
        "prequel_titles": [],
        "resolver_version": 4,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert en._read_cache(path, media_episode=8, allow_legacy=True) is None
    payload["resolver_version"] = 5
    path.write_text(json.dumps(payload), encoding="utf-8")
    cached = en._read_cache(path, media_episode=8, allow_legacy=True)
    assert cached is not None and cached.offset == 0
    assert time.time() - path.stat().st_mtime < en._ZERO_OFFSET_CACHE_SECONDS
