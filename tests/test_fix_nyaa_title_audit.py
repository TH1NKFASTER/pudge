"""The latest nyaa release names against the search rules (2026-11 audit, 3750 names).

* "H.264"/"x265" and audio channels ("DDP5.1", "AAC2.0") were read as the episode: a season
  pack "Show S01 1080p ... H.264" was episode 264, so it was no season pack (no batch word,
  and a number); a film "(2018) ... H.264" was episode 264 in the library too.
* A year was the episode ("Show (1997)", "Show S01 Season 1 2026").
* "S01E08v2" (a re-release) was not read as episode 8.
* "Season 2 - 08" / "Part 2 - 07" was a pack of episodes 2-8: weekly episodes survived only
  when AniList's season agreed with the title's.
* (7574 names) "S01E67–S01E69" (an en dash) was episode 69, and "Episodes 922-935" of a
  long-running show was no pack (ranges stopped at 500).
Invented names in the shapes seen on nyaa.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from pudge.filename import parse_anime_filename
from pudge.providers import nyaa


@pytest.mark.parametrize(
    "title",
    [
        "Sample Show S01 1080p NF WEB-DL DDP5.1 H.264-GRP (Dual-Audio, Multi-Subs)",
        "[Grp] Sample Show S01 REPACK 1080p CR WEB-DL Dual-Audio DDP 2.0 H.264 | Sample Show",
        "[Grp] Sample Film (1997) 1080p AMZN WEB-DL DDP2.0 H.264 (English-Sub)",
        "[Grp] Sample Film (2025) 1080p BILI WEB-DL AAC2.0 H.265 (Multi-Subs)",
        "Sample Show S01 Season 1 2026 1080p NF WEBRip Dual Audio AAC5.1 10bits x265-Grp",
        "Sample Film 1989 1080p BluRay x264 AC3 DTS-MA - Grp.mkv",
        "Sample.Show.2012.BluRay.1080p.AVC.Opus.2.0",
    ],
)
def test_codecs_channels_and_years_are_no_episode(title: str) -> None:
    assert nyaa.release_episode(title) is None
    assert nyaa._release_episode_match(title) == (None, False)


def test_a_season_pack_named_with_its_codec_is_a_season_pack() -> None:
    finished = SimpleNamespace(
        episodes=12, media_status="FINISHED", next_airing_episode=None, released_episodes=12
    )
    assert nyaa._season_pack_shape(finished, "Sample Show S01 1080p NF WEB-DL DDP5.1 H.264-GRP")


def test_versioned_and_long_running_episodes_keep_their_number() -> None:
    assert nyaa._release_episode_match("[Grp] Sample Show S01E08v2 1080p WEB-DL AAC2.0 H.264") == (8, True)
    assert nyaa.release_episode("[Grp] Sample Show E07v2 [1080p]") == 7
    assert (
        nyaa.release_episode("Sample Show S01E1221 A Title 5 Pt 2 1080p CR WEB-DL AAC2.0 H.264-GRP") == 1221
    )
    assert nyaa.release_episode("[Grp] Sample Show - 1150 (1080p) [ABCD1234].mkv") == 1150
    assert nyaa.release_episode("[Grp] Sample Show - 05 (1080p) [ABCD1234].mkv") == 5
    assert nyaa.release_episode("[Grp] Sample Show 86 - 05 [1080p]") == 5


@pytest.mark.parametrize(
    ("title", "episode"),
    [
        ("[Grp] Sample Show Season 2 - 08 [1080p CR WEB-DL AVC AAC][MultiSub][ABCD1234]", 8),
        ("[Grp] Sample Show Part 2 - 07 [1080p CR WEBRip HEVC AAC][MultiSub][ABCD1234]", 7),
        ("[Grp] Sample Show 2nd Season Part 2 - 07 [720p DSNP WEB-DL AVC AAC]", 7),
        ("[Grp] Sample Show Season 02 - 08 [1080p]", 8),
        ("[Grp] Sample Show - S03E08 [WEB 1080p] | Sample Show Season 3 - 08", 8),
    ],
)
def test_a_season_or_part_number_and_its_episode_are_no_pack(title: str, episode: int) -> None:
    assert nyaa.release_episode_range(title) is None
    assert nyaa.release_title_is_pack(title) is False
    assert nyaa.release_episode(title) == episode


def test_real_ranges_stay_packs() -> None:
    assert nyaa.release_episode_range("[Grp] Sample Show 2nd Season - 01 ~ 25 [1080p]") == (1, 25)
    assert nyaa.release_episode_range("[Grp] Sample Show - 01-12 [1080p][Batch]") == (1, 12)
    assert nyaa.release_episode_range("Sample Show S02E01-12 1080p") == (1, 12)
    assert nyaa.release_title_is_pack("[Grp] Sample Show Season 2 [Batch]")


def test_the_library_reads_no_codec_as_an_episode() -> None:
    assert parse_anime_filename("Sample Film (2018) 1080p AMZN WEB-DL MULTi DDP5.1 H.264.mkv").episode is None
    assert parse_anime_filename("Sample Film (2025) 1080p BILI WEB-DL AAC2.0 H.265.mkv").episode is None
    assert parse_anime_filename("[Grp] Sample Show - 05 [1080p H.264].mkv").episode == 5
    assert parse_anime_filename("Sample.Show.S01E05.1080p.WEB-DL.H.264-GRP.mkv").episode == 5
    assert parse_anime_filename("Sample Show - 06 (1080p x265 AAC2.0).mkv").episode == 6


def test_dash_variants_and_long_runners_are_ranges() -> None:
    title = "[Grp] Sample Show - S01E67–S01E69 (The Sample Prequel)"
    assert nyaa.release_episode_range(title) == (67, 69) and nyaa.release_title_is_pack(title)
    assert nyaa.release_episode_range("[Grp] Sample Show (2005) Episodes 922-935 [1080p x265 AAC]") == (
        922,
        935,
    )
    assert nyaa.release_episode_range("[Grp] Sample Show - 01〜12 [BD 1080p]") == (1, 12)
    # A bare pair past 500 is still no range (resolutions, title numbers).
    assert nyaa.release_episode_range("[Grp] Sample Show 600-700 [1080p]") is None
