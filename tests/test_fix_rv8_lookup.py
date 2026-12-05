"""Review round 8 (lookup): a later season's own episode number is never its first episode.

"Boku no Hero Academia 2nd Season" has 25 episodes after the first season's 13, so its
episode 1 is also absolute 14. A release named "S02E14" (the second season's 14th) was
read as that alias and taken for episode 1, scoring the same as the real one. A number
with the entry's own season marker, within the season's length, is local now; a bare
"- 14" stays the absolute alias.

Jimaku: "[Erai-raws] Ranma 1-2 (2024) - 05" was read as a file for episodes 1-2 (and every
episode's file was a candidate for episodes 1 and 2, the episode-5 one refused for 5).
Invented releases only.
"""

from __future__ import annotations

from pudge.episode_numbering import match_release_episode
from pudge.manager_models import LibraryAnime
from pudge.providers.jimaku import _own_episode_range, explicit_episode_range
from pudge.release_parser import parse_release_name
from test_fix_jimaku_lookup_errors import jimaku  # noqa: F401 - fixture

MHA2 = LibraryAnime(
    media_id=21856,
    title="Boku no Hero Academia 2nd Season",
    titles=["My Hero Academia Season 2"],
    episodes=25,
    format="TV",
    media_status="FINISHED",
    relations=[{"relation_type": "PREQUEL", "title": "Boku no Hero Academia"}],
)


def _match(name: str, episode: int = 1):
    return match_release_episode(MHA2, parse_release_name(name), episode, alternative_episodes=(14,))


def test_the_seasons_own_fourteenth_episode_is_not_its_first() -> None:
    local = _match("[Judas] Boku no Hero Academia - S02E14 [1080p].mkv")
    assert local.status == "rejected"
    absolute = _match("[Group] Boku no Hero Academia - 14 [1080p].mkv")
    assert absolute.status == "resolved" and absolute.scheme_id == "absolute-alias"
    assert _match("[Judas] Boku no Hero Academia - S02E01 [1080p].mkv").status == "resolved"
    # Past the season's length a season-marked number can only be the alias.
    past = match_release_episode(
        MHA2,
        parse_release_name("[Group] Boku no Hero Academia S2 - 26 [1080p].mkv"),
        1,
        alternative_episodes=(26,),
    )
    assert past.scheme_id == "absolute-alias"


def test_a_numbered_title_is_not_an_episode_range() -> None:
    ranma = "[Erai-raws] Ranma 1-2 (2024) - 05 [1080p NF WEB-DL AVC EAC3][MultiSub].ja.srt"
    assert explicit_episode_range(ranma) is None
    assert _own_episode_range(ranma, 5) is None
    assert _own_episode_range("[G] Ranma 1-2 S01E05.ja.srt", 5) is None  # its own number is outside
    double = "[G] Show - 01-02 [1080p].ja.srt"
    assert explicit_episode_range(double) == (1, 2)
    assert _own_episode_range(double, 1) == (1, 2) and _own_episode_range(double, None) == (1, 2)


def test_one_entry_whose_files_fail_does_not_end_the_lookup(jimaku, tmp_path) -> None:
    import httpx

    from test_fix_jimaku_lookup_errors import FRIEREN, SRT, _files, _lookup

    names = ["Sousou no Frieren - 05.ja.srt"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/entries/search":
            return httpx.Response(
                200,
                json=[
                    {"id": 9, "name": "Sousou no Frieren", "anilist_id": 154587},  # merged away: 404
                    {"id": 10, "name": "Sousou no Frieren", "anilist_id": 154587},
                ],
            )
        if request.url.path == "/api/entries/9/files":
            return httpx.Response(404)
        if request.url.path.endswith("/files"):
            return httpx.Response(200, json=_files(names))
        return httpx.Response(200, content=SRT)

    jimaku["handler"] = handler
    video = tmp_path / "[SubsPlease] Sousou no Frieren - 05 (1080p).mkv"
    video.write_bytes(b"x")
    assert [candidate.name for candidate in _lookup(jimaku, video, FRIEREN)] == names


def test_jimaku_down_answers_from_the_last_entry_list(tmp_path) -> None:
    import os

    import httpx

    from pudge.providers.jimaku import JimakuClient

    answers = [httpx.Response(200, json=[{"id": 1}]), httpx.Response(503)]
    client = JimakuClient("https://jimaku.cc", "test-key", cache_dir=tmp_path)
    client.client = httpx.Client(transport=httpx.MockTransport(lambda request: answers.pop(0)))
    client._acquire_request_slot = lambda path: None
    assert client._get_json("/api/entries/1/files") == [{"id": 1}]
    for cached in (tmp_path / "jimaku-api").glob("*.json"):
        os.utime(cached, (0, 0))  # expired
    assert client._get_json("/api/entries/1/files") == [{"id": 1}]


def test_a_later_parts_pack_numbered_on_is_the_whole_entry() -> None:
    from pudge.episode_numbering import EpisodeNumbering
    from pudge.providers.nyaa import release_is_safe_batch_candidate, score_release
    from test_fix_movie_vs_tv_batch_same_title import _release

    part2 = LibraryAnime(
        media_id=166873,
        title="Mushoku Tensei II: Isekai Ittara Honki Dasu Part 2",
        titles=[
            "Mushoku Tensei II: Isekai Ittara Honki Dasu Part 2",
            "Mushoku Tensei: Jobless Reincarnation Season 2 Part 2",
        ],
        episodes=12,
        format="TV",
        relations=[{"relation_type": "PREQUEL", "title": "Mushoku Tensei II: Isekai Ittara Honki Dasu"}],
    )
    numbering = EpisodeNumbering(
        media_episode=1,
        release_episode=36,
        offset=35,
        aliases=(36,),
        prequel_titles=(),
        chain=(),
        source="graph",
        season_aliases=(("tvdb", 2, 13),),
    )

    def score(title: str, context=numbering):
        return score_release(
            _release(title, size_gib=14.0, is_batch=True, info_hash="d" * 40),
            part2,
            episode=None,
            batch=True,
            trusted_groups=[],
            preferred_groups=[],
            blocked_groups=[],
            preferred_resolution="1080p",
            min_seeders=1,
            target_episode_min_bytes=250 * 1024 * 1024,
            target_episode_max_bytes=12000 * 1024 * 1024,
            numbering_context=context,
        )

    season = score("[SubsPlease] Mushoku Tensei S2 (13-24) (1080p) [Batch]")
    assert "full-series-range" in season.reasons, season.reasons
    assert release_is_safe_batch_candidate(part2, season)
    absolute = score("[Group] Mushoku Tensei II Part 2 (36-47) (1080p) [Batch]")
    assert "full-series-range" in absolute.reasons, absolute.reasons
    # A part of the entry is a part; without the numbering nothing changes.
    assert "full-series-range" not in score("[SubsPlease] Mushoku Tensei S2 (13-20) (1080p) [Batch]").reasons
    assert (
        "full-series-range"
        not in score("[SubsPlease] Mushoku Tensei S2 (13-24) (1080p) [Batch]", None).reasons
    )


def test_a_later_part_counted_on_in_its_tvdb_season_is_matched_with_that_season() -> None:
    from pudge.episode_numbering import EpisodeNumbering
    from pudge.providers.nyaa import _release_is_eligible_for_episode, score_release
    from test_fix_movie_vs_tv_batch_same_title import _release

    part2 = LibraryAnime(
        media_id=166873,
        title="Mushoku Tensei II: Isekai Ittara Honki Dasu Part 2",
        titles=["Mushoku Tensei II: Isekai Ittara Honki Dasu Part 2", "Mushoku Tensei S2 Part 2"],
        episodes=12,
        format="TV",
        relations=[{"relation_type": "PREQUEL", "title": "Mushoku Tensei II: Isekai Ittara Honki Dasu"}],
    )
    numbering = EpisodeNumbering(
        media_episode=1,
        release_episode=36,
        offset=35,
        aliases=(36,),
        prequel_titles=(),
        chain=(),
        source="graph",
        season_aliases=(("tvdb", 2, 13),),
    )
    season_named = "[SubsPlease] Mushoku Tensei S2 - 13 (1080p) [ABCD1234].mkv"
    match = match_release_episode(
        part2, parse_release_name(season_named), 1, numbering, alternative_episodes=(36,)
    )
    assert (match.status, match.mapped_media_episode, match.rule_id) == (
        "resolved",
        1,
        "external-season-alias",
    )
    assert _release_is_eligible_for_episode(season_named, 1, part2, (36,), numbering)
    # Without the season marker, or for another episode, 13 is not this episode.
    assert not _release_is_eligible_for_episode(
        "[Group] Mushoku Tensei - 13 (1080p).mkv", 1, part2, (36,), numbering
    )
    assert not _release_is_eligible_for_episode(season_named, 2, part2, (37,), numbering)
    assert not _release_is_eligible_for_episode(season_named, 1, part2, (36,), None)
    scored = score_release(
        _release(season_named, size_gib=1.4, is_batch=False, info_hash="e" * 40),
        part2,
        episode=1,
        batch=False,
        trusted_groups=["SubsPlease"],
        preferred_groups=[],
        blocked_groups=[],
        preferred_resolution="1080p",
        min_seeders=1,
        target_episode_min_bytes=250 * 1024 * 1024,
        target_episode_max_bytes=12000 * 1024 * 1024,
        alternative_episodes=(36,),
        numbering_context=numbering,
    )
    assert "wrong-episode" not in scored.reasons and "season-ep=2x13" in scored.reasons, scored.reasons


def test_a_sequels_own_title_numbered_from_one_is_not_another_season() -> None:
    from pathlib import Path

    from pudge.models import VideoIdentity
    from pudge.providers.jimaku import JimakuClient
    from test_fix_jimaku_file_names import _file

    own = _file("本好きの下剋上.領主の養女.S01E06.フェシュピールコンサート.WEBRip.TVer.ja[cc].srt")
    first_season = _file("本好きの下剋上.S01E06.WEBRip.Netflix.ja[cc].srt")
    identity = VideoIdentity(title="Honzuki no Gekokujou", episode=6, season=4)
    client = JimakuClient("https://jimaku.cc", "key")
    try:
        ranked = client.rank_files(
            [own, first_season],
            identity,
            Path("[Group] Honzuki no Gekokujou S4 - 06 (1080p).mkv"),
            own_titles=("Honzuki no Gekokujou: Ryoushu no Youjo", "本好きの下剋上 領主の養女"),
        )
        unlisted = client.rank_files(
            [_file(own.name)], identity, Path("[Group] Honzuki no Gekokujou S4 - 06 (1080p).mkv")
        )
    finally:
        client.close()
    by_name = {item.name: item for item in ranked}
    assert by_name[own.name].details["season_match"] == "own_title" and by_name[own.name].score >= 45
    # The series' first season stays another season, and without the entry's titles nothing changes.
    assert by_name[first_season.name].details.get("hard_reject_reason") == "season_mismatch"
    assert unlisted[0].details.get("hard_reject_reason") == "season_mismatch"


def test_jimaku_file_names_that_hid_their_episode() -> None:
    from pudge.filename import parse_anime_filename

    for name, episode in (
        ("[Nekomoe kissaten] Non Non Biyori Nonstop 08 [WebRip 1080p HEVC-10bit AAC].JPSC.ass", 8),
        ("[Nekomoe kissaten] Senryuu Shoujo 03 [BDRip 1080p HEVC-10bit FLAC].SC&JA.ass", 3),
        ("[Nev Retimed] Hataraku Maou-sama! 05話[日本語字幕].ass", 5),
        ("葬送のフリーレン 第05話.srt", 5),
        ("自動販売機に生まれ変わった俺は迷宮を彷徨う #10 [字]-2023-09-06-JPTVclub.srt", 10),
        ("クズの本懐 #04 Bad Apple!! (Hulu).srt", 4),
        ("[Suzu-Kaze&POPGO][Dorohedoro][12FIN][BDRip_1080P][X265_Main10p_Flac_Chap](A7595605).srt", 12),
    ):
        assert parse_anime_filename(name).episode == episode, name
    # The bracketed number, not the title's own number left at the end ("Zom 100").
    for name in ("[Nekomoe kissaten] Zom 100 [03][Web].JPSC.ass", "[Group] Zom 100 [03].ass"):
        parsed = parse_anime_filename(name)
        assert (parsed.episode, parsed.title) == (3, "Zom 100"), name
    assert parse_anime_filename("[Group] Show 05 [720].ass").episode == 5  # a resolution
    # Four episodes in one capture are not episode 1; a title's own number is not one either.
    assert parse_anime_filename("スローループ #01-#04 [字]-2024-03-02-JPTVclub.srt").episode is None
    assert parse_anime_filename("[Group] Show #1 Fan - 05.srt").episode == 5
