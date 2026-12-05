"""A remake's release named scene style, with its year bare, is not the old series'.

"Sgt Frog 2026 S01E06" (ToonsHub, AnoZu, VARYG) kept 2026 as part of the title: the year check
knew only "Title (2026) - 06", so the remake's sixth episode could pass as the 2004 series'.
Now a bare year right after the title and before the episode is the series' year: newer than
the entry is another series; older only where both are a first season (a later season keeps
its first season's year: "Ranma 1-2 2024 S03E07" is the 2026 third season). A year in the
entry's own names is part of the name; a year past next year is a name (Maou 2099); Blu-ray
names keep their years as before. Invented library entries.
"""

from __future__ import annotations

from pudge.manager_models import LibraryAnime
from pudge.providers.nyaa import release_identity_mismatch_reason


def _tv(media_id: int, title: str, year: int, *titles: str) -> LibraryAnime:
    return LibraryAnime(
        media_id=media_id, title=title, titles=list(titles), format="TV", season_year=year, episodes=12
    )


FROG_2004 = _tv(1, "Keroro Gunsou", 2004, "Sgt. Frog")
FROG_2026 = _tv(2, "Keroro (2026)", 2026, "Sgt. Frog (2026)")
RANMA_1989 = _tv(3, "Ranma 1/2", 1989)
RANMA_2024_S3 = _tv(4, "Ranma 1/2 3rd Season", 2026)
HXH_2011 = _tv(5, "Hunter x Hunter (2011)", 2011, "Hunter x Hunter")
MAOU = _tv(6, "Maou 2099", 2024)


def test_a_newer_bare_year_is_another_series() -> None:
    frog = "[ToonsHub] Sgt Frog 2026 S01E06 1080p CR WEB-DL AAC2.0 H.264 (Multi-Subs)"
    assert release_identity_mismatch_reason(FROG_2004, frog) == "cross-season-year"
    assert release_identity_mismatch_reason(
        FROG_2004, "Sgt.Frog.2026.S01E06.1080p.CR.WEB-DL.AAC2.0.H.264-VARYG"
    ) == ("cross-season-year")
    assert release_identity_mismatch_reason(FROG_2026, frog) is None
    ranma = "Ranma 1-2 2024 S01E05 1080p NF WEB-DL MULTi AAC2.0 H.264-VARYG"
    assert release_identity_mismatch_reason(RANMA_1989, ranma) == "cross-season-year"


def test_a_later_season_keeps_its_first_seasons_year() -> None:
    third = "[ToonsHub] Ranma 1-2 2024 S03E07 1080p NF WEB-DL MULTi AAC2.0 H.264 (Multi-Audio, Multi-Subs)"
    assert release_identity_mismatch_reason(RANMA_2024_S3, third) is None
    # An older first season is another series, though.
    assert release_identity_mismatch_reason(
        HXH_2011, "Hunter x Hunter 1999 S01E05 1080p CR WEB-DL AAC2.0"
    ) == ("cross-season-year")


def test_a_year_that_is_part_of_the_name_stays_the_name() -> None:
    assert (
        release_identity_mismatch_reason(HXH_2011, "Hunter x Hunter 2011 S01E05 1080p CR WEB-DL AAC2.0")
        is None
    )
    assert (
        release_identity_mismatch_reason(MAOU, "[Chihiro] Maou 2099 - 09 [1080p CR WEB-DL HEVC AAC].mkv")
        is None
    )
    # Blu-ray names as before (their years can be the disc's).
    assert release_identity_mismatch_reason(FROG_2004, "Sgt.Frog.2026.S01E06.1080p.BDRip.x264") is None
