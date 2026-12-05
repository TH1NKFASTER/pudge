"""The nyaa audit, 50981 names (2008 to 2026, the groups and the naming styles).

97% were read right in a checked sample of 300. The misses: Chinese "第1话" had no episode
(442 names); "A Returner's Magic Should Be Special S02E08" was a special, so the show could
not be found (192); "BluRay.10-Bit" was episode 10 (246, season packs among them); "Nisekoi
2 - 09" was a pack of 2-9 (109); "Show_Ep07_" and "Show_S01E05_" had no episode; "第01-28話"
was no pack; "480 x 360" and "29.9fps" were episodes; "Vol 5", "Pack 3" and "V.2" were
seasons. A second sample of 200 names not looked at before had 9 misses: "Strike Witches 2 -
11" and "Eyeshield 21 - 83" were packs; "Show - Episode 6" was season 6; "Season 01 ...
COMPLETE" and "Show 100 Years (Season 1) [Batch]" had an episode; "Show 19 OVA", "1080p 265
HEVC" and "143.8561fps" were episodes; an "Omake Shorts - 03" was episode 3. ("Persona 5 -
05" stays season 5 as "Kaiju No. 8 - 05" stays 8: the library's own title is read the same
way.) Invented names in the shapes seen on nyaa.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from pudge.filename import parse_anime_filename
from pudge.providers import nyaa


@pytest.mark.parametrize(
    ("title", "episode"),
    [
        ("[Grp] - Sample Show Season 4 - 第1话 - [1080p BILIBILI COM WEB-DL]", 1),
        ("[Grp] - 样本 Sample Show 第三季 - 第07话 - [1080p WEB-DL]", 7),
        ("[Grp] Sample Show 第12集 [1080p]", 12),
        ("[Grp] Sample Magic Should Be Special S02E08 1080p CR WEB-DL AAC2.0 H.264 (Sample)", 8),
        ("[Grp] Sample Show Special - S01E03 [1080p]", 3),
        ("[Grp] - Sample Tokubetsu desu - S02E08 [1080p WEB-DL] [A Sample Magic Should Be Special]", 8),
        ("[Grp] - A Sample Magic Should Be Special Season2 - 第02话 - [1080p WEB-DL]", 2),
        ("[Grp]_Sample_Show_Ep07v3_(D586C57F).mkv", 7),
        ("[Grp]_Sample_Show_S01E05_[720p].mkv", 5),
        ("[Grp] Sample Show 12 ( 480 x 360 ).mp4", 12),
        ("[Grp] Sample Show 03 (704x400 X264-PCM 29.9fps)-[K89].avi", 3),
    ],
)
def test_the_51k_audit_episodes(title: str, episode: int) -> None:
    assert nyaa.release_episode(title) == episode
    assert nyaa.release_title_is_pack(title) is False


def test_the_51k_audit_specials_packs_and_seasons() -> None:
    # Still specials: the word after the episode marker, or no regular SxxEyy at all.
    assert nyaa.release_episode("[Grp] Sample Show - S01E05 Special [1080p]") is None
    assert nyaa.release_episode("[Grp] Sample Show - Specials - 03 (720p) [495E351F].mkv") is None
    assert nyaa.release_episode("[Grp] Sample Show S01E13 (Special) [1080p] [HEVC WEBRip DDP]") is None
    # Season packs and films named with their bit depth after a dot.
    pack = "Sample.Show.S03.1080p.BluRay.10-Bit.FLAC5.1.x265-GRP (Sample 3rd Season)"
    assert nyaa.release_episode(pack) is None
    finished = SimpleNamespace(
        episodes=12, media_status="FINISHED", next_airing_episode=None, released_episodes=12
    )
    assert nyaa._season_pack_shape(finished, pack)
    assert nyaa.release_episode("Sample.Film.2023.1080p.BluRay.10-Bit.FLAC5.1.x265-GRP") is None
    # A bare title number before a padded episode; real ranges stay ranges.
    assert nyaa.release_episode_range("[Grp] Sample Show 2 - 09 [D8305ED6].mkv") is None
    assert nyaa.release_episode("[Grp] Sample Show 2 - 09 [D8305ED6].mkv") == 9
    assert nyaa.release_episode_range("Sample Show 1 - 12 Final") == (1, 12)
    assert nyaa.release_episode_range("[Grp] Sample Show 01-12 [480p]") == (1, 12)
    assert nyaa.release_episode_range("[Grp] サンプル 第01-28話") == (1, 28)
    assert nyaa.release_episode_range("[HDTV] サンプル 第01～19話(1280×720).rar") == (1, 19)
    # Volumes and versions are no seasons.
    assert nyaa._season_number("[Grp] Sample Show - Vol 5 (1920x1080 Hi10P BD FLAC)") is None
    assert nyaa._season_number("[Grp] Sample Show - Pack 3") is None
    assert nyaa._season_number("Sample Show Hot Springs OVA DVD-Remux V.2") is None
    assert nyaa._season_number("[Grp] Sample Show 2 - 05 [1080p]") == 2


def test_the_library_reads_the_same_names() -> None:
    assert parse_anime_filename("[Grp] - Sample Show Season 4 - 第1话 - [1080p WEB-DL].mkv").episode == 1
    assert parse_anime_filename("[Grp] Sample Magic Should Be Special S02E08 1080p WEB-DL.mkv").episode == 8
    assert parse_anime_filename("Sample.Film.2023.1080p.BluRay.10-Bit.FLAC5.1.x265-GRP.mkv").episode is None
    assert parse_anime_filename("[Grp] 全集 Sample Show.mkv").episode is None


def test_the_second_sample_of_200() -> None:
    for title, episode, season in (
        ("[Grp] Sample Witches 2 - 11 [480p]", 11, 2),
        ("Sample Shield 21 - 83 [Grp]", 83, None),
        ("[Grp] Sample Persona 5 - 05 (1280x720 Hi10P AAC) [D2D9D705].mkv", 5, 5),
        ("[Grp] Sample Land - Episode 6 (English)", 6, None),
    ):
        assert nyaa.release_episode(title) == episode, title
        assert nyaa.release_title_is_pack(title) is False, title
        assert nyaa._season_number(title) == season, title
    # A range starts at 1 or is written without spaces.
    assert nyaa.release_episode_range("[Grp] Sample Show 1 - 12") == (1, 12)
    assert nyaa.release_episode_range("[Grp] Sample Show Remastered 123-145 [720p BD AV1]") == (123, 145)
    assert nyaa.release_episode_range("[Grp] Sample Show - 13 - 24") == (13, 24)
    for title in (
        "[Grp] Sample Show : Season 01 S01 [2013] COMPLETE 1080p BDRip x265 FLAC 2.0",
        "[Grp] Sample Tail 100 Years Quest (Season 1) [BD][1080p][HEVC 10bit x265] [Batch]",
        "[Grp] Sample Nineteen 19 OVA (1990) [LDrip, AVC, FLAC]",
        "Sample Name. 2016 1080p 265 HEVC FLAC 5.1-Grp",
        "[Grp] Sample Movie (Dual-Audio DDP5.1) (Web) x265 10bit 1080p 143.8561fps.mkv",
        "[Grp] Sample Summoner - Omake Shorts - 03 (1080p) [C2544FB4].mkv",
    ):
        assert nyaa.release_episode(title) is None, title
    assert nyaa._season_number("[Grp] Sample Show Season 01 [1080p]") == 1
    assert nyaa.release_episode("[Grp] Sample Show Season 01 [1080p]") is None
    assert nyaa.release_episode("[Grp]Sample Show II Second Season 05[h264][1F12E42D].mkv") == 5
