"""Jimaku aliases ask the relation chain online also when exact rules keep the season local.

Black Clover 2nd Season has an Anime-Lists rule (TVDB season 2, offset 0): its episode 8 stays
8 there. With such a rule the Jimaku aliases stayed offline, so the chain's 178 (after the 170
episodes of "Black Clover") was never asked for and the only upload ("[NanakoRaws] Black Clover
S2 - 178") was rejected as another episode.
"""

from __future__ import annotations

from pudge import episode_numbering as en
from pudge.models import AniListAnime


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


def test_jimaku_asks_the_chain_online_when_exact_rules_keep_the_season_local(tmp_path, monkeypatch) -> None:
    # Black Clover 2nd Season has an Anime-Lists rule (TVDB season 2, offset 0): episode 8 stays
    # 8 there. The Jimaku aliases used to stay offline in that case, so the chain's 178 was never
    # asked for and the only upload ("Black Clover S2 - 178") was rejected.
    import logging

    import pudge.cli as cli
    from pudge.config import AppConfig

    cfg = AppConfig()
    cfg.paths.cache_dir = tmp_path / "cache"
    cfg.library.database_path = tmp_path / "library.sqlite3"
    cfg.anilist.enabled = True
    second = _anime(195604, "Black Clover 2nd Season", None)
    monkeypatch.setattr(cli, "has_external_rules", lambda _anime, _cfg: True)
    from pudge.external_episode_numbering import EpisodeMappingRule

    rule = EpisodeMappingRule(
        source_scheme="anilist",
        target_scheme="tvdb",
        anilist_id=195604,
        anidb_id=19000,
        tvdb_id=331753,
        target_season=2,
        kind="offset",
        offset=0,
    )
    monkeypatch.setattr(en, "_external_rules", lambda *_args, **_kwargs: (rule,))
    asked = []

    def live(self, start, episode):
        asked.append(episode)
        return 170 + episode, [_anime(97940, "Black Clover", 170, year=2017), start]

    monkeypatch.setattr(cli.AniListClient, "absolute_episode_number", live)

    assert cli._jimaku_episode_aliases(second, 8, cfg, logging.getLogger("test")) == (178,)
    assert asked == [8]
