"""A season-pack search does not mistake a single episode numbered across seasons
(S03E49 = season 3 episode 1) for a pack: it is penalized like any single episode."""

from __future__ import annotations

from pudge.manager_models import LibraryAnime, NyaaRelease
from pudge.providers.nyaa import score_release


def _release(title: str, size_gib: float) -> NyaaRelease:
    return NyaaRelease(
        title=title,
        link="https://releases.invalid/view/1",
        torrent_url="https://releases.invalid/download/1.torrent",
        info_hash="b" * 40,
        size_text=f"{size_gib} GiB",
        size_bytes=int(size_gib * 1024**3),
        seeders=600,
        leechers=10,
        downloads=2000,
        trusted=False,
        remake=False,
        group="VARYG",
    )


def _score(release: NyaaRelease) -> NyaaRelease:
    anime = LibraryAnime(
        media_id=195516,
        title="Kusuriya no Hitorigoto 3rd Season",
        titles=["Kusuriya no Hitorigoto 3rd Season", "The Apothecary Diaries Season 3"],
        episodes=24,
    )
    return score_release(
        release,
        anime,
        episode=None,
        batch=True,
        trusted_groups=[],
        preferred_groups=[],
        blocked_groups=[],
        preferred_resolution="1080p",
        min_seeders=1,
        target_episode_min_bytes=250 * 1024 * 1024,
        target_episode_max_bytes=3500 * 1024 * 1024,
    )


def test_an_absolute_numbered_single_episode_is_not_a_pack() -> None:
    single = _score(_release("The Apothecary Diaries S03E49 1080p CR WEB-DL AAC2.0 H.264-VARYG", 1.4))
    assert any(reason.startswith("single-episode=") for reason in single.reasons)
    assert "not-a-pack" in single.reasons


def test_a_real_season_pack_still_counts_as_one() -> None:
    pack = _score(_release("The Apothecary Diaries S03 1080p CR WEB-DL AAC2.0 H.264-VARYG", 30.0))
    assert not any(reason.startswith("single-episode=") for reason in pack.reasons)


def _entry(title: str, episodes: int = 24) -> LibraryAnime:
    return LibraryAnime(media_id=1, title=title, titles=[title], episodes=episodes)


def _scored(name: str, size_gib: float, anime: LibraryAnime, episode: int | None) -> NyaaRelease:
    return score_release(
        _release(name, size_gib),
        anime,
        episode=episode,
        batch=episode is None,
        trusted_groups=[],
        preferred_groups=[],
        blocked_groups=[],
        preferred_resolution="1080p",
        min_seeders=1,
        target_episode_min_bytes=250 * 1024 * 1024,
        target_episode_max_bytes=3500 * 1024 * 1024,
    )


def test_two_spaced_numbers_are_a_pack_when_the_title_holds_no_such_number() -> None:
    name, show = "[Group] Sample Show 13 - 24 [BD 1080p]", _entry("Sample Show")
    single = _scored(name, 15.0, show, 24)
    assert {"episode-pack", "range=13-24"} <= set(single.reasons) and single.score < 0
    pack = _scored(name, 15.0, show, None)
    assert "range=13-24" in pack.reasons and "not-a-pack" not in pack.reasons


def test_a_number_of_the_title_and_an_episode_stay_one_episode() -> None:
    for name, title, episode in (
        ("[Group] Sample 21 - 83 [1080p]", "Sample 21", 83),
        ("[Group] Sample Show 2 - 11 [1080p]", "Sample Show 2", 11),
        ("[Group] Sample Show - 24 [1080p]", "Sample Show", 24),
    ):
        found = _scored(name, 1.4, _entry(title, 145), episode)
        assert not any(reason.startswith("range=") for reason in found.reasons), name
        assert f"ep={episode}" in found.reasons, name
    # The size of one episode: no pack of twelve, whatever the name says.
    small = _scored("[Group] Sample Show 13 - 24 [1080p]", 0.3, _entry("Sample Show"), None)
    assert "not-a-pack" in small.reasons
