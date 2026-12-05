"""A third sample of 200 nyaa names, none looked at before: 196 read right.

The misses: "Maou no Ore ga ... Dou Medereba Ii [Blu-ray]" was season 2 (the word "ii" read
as the roman II); "Brave 10 (2012)" was episode 10; an episode hidden by zero-width spaces
("Shikabane​_Hime​_Aka​_-​_01") had no number. (A roman "X" stays season
10 as the library reads its own title the same way.) Invented names in the shapes seen.
"""

from __future__ import annotations

from pudge.providers import nyaa


def test_the_third_sample() -> None:
    assert nyaa._season_number("[Grp] Sample Ore ga Dou Medereba Ii [Blu-ray 1080p HEVC FLAC]") is None
    assert nyaa._season_number("[Grp] Sample Senki II - 03 [1080p]") == 2
    assert nyaa._season_number("[Grp] Sample Show X - 05 [1080p]") == 10
    assert nyaa.release_episode("[Grp] Sample 10 (2012) [848x480 h264 BD AAC]") is None
    assert nyaa.release_episode("[Grp] Sample Show 10 [1080p]") == 10
    assert nyaa.release_episode("[Grp] Sample Show - 10 (2012) [1080p]") == 10
    hidden = "[Grp]​_Sample​_Hime​_-​_01​_[9742A5A7].mkv"
    assert nyaa.release_episode(hidden) == 1
    assert nyaa.release_title_is_pack(hidden) is False
