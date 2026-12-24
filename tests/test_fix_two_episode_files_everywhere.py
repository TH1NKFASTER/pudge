"""A file with two episodes ("Show - 01-02") counts for both of them everywhere.

``Database.has_episode`` and ``ready_episode`` knew it since such files are supported; these
places looked at the first number only:

* Planning's "download the episodes": a premiere released as one file is offered for episode 1,
  so episode 2 was "not found" and nothing at all was downloaded. Such a file already in the
  library had the same effect.
* Watching: a finished season with such a file "missed" episode 2, so its season pack was
  downloaded next to it.
* "All episodes ready" never came, and the notification for the episode after such a file was
  not held back when that one could be played already.
* Search and "Why is it not ready" did not find the file by its second number.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from pudge.manager_models import LibraryAnime, LibraryEpisode, file_of_episode
from pudge.personal_schedule import READY_BEFORE_PLAYBACK
from test_fix_planning_all_episodes_or_none import _Manager, _run, _statuses
from test_web_app import make_api

SHOW = 71


def _double(first: int) -> SimpleNamespace:
    return SimpleNamespace(
        title=f"[Grp] Show - {first:02d}-{first + 1:02d}",
        size_bytes=900 * 2**20,
        reasons=[f"ep={first}", f"double-episode={first}-{first + 1}"],
    )


class _Doubles(_Manager):
    """Releases by episode; the ones of ``doubles`` hold the next episode too."""

    def __init__(self, found: set[int], doubles: set[int]) -> None:
        super().__init__(found=found | doubles)
        self.singles, self.doubles = found, doubles

    def release_candidates(self, media_id: int, **kwargs):
        releases = super().release_candidates(media_id, **kwargs) if kwargs["episode"] in self.singles else []
        if not releases:
            self.calls.append(("search", kwargs["episode"]))
        return ([_double(kwargs["episode"])] if kwargs["episode"] in self.doubles else []) + releases

    def add_release_candidates(self, media_id: int, eligible, **kwargs):
        self.calls.append(("titles", tuple(item.title for item in eligible)))
        return super().add_release_candidates(media_id, eligible, **kwargs)


def test_a_premiere_in_one_file_is_taken_for_both_episodes() -> None:
    manager = _Doubles(found={3, 4}, doubles={1})
    state, removed = _run(manager, local=[], total=4)
    assert state["status"] == "done" and removed == []
    assert _statuses(state) == [(1, "added"), (2, "added"), (3, "added"), (4, "added")]
    assert [row["release"] for row in state["episodes"]][:2] == ["[Grp] Show - 01-02"] * 2
    # Episode 2 is not searched (nothing but the file it is in exists for episode 1), nor added.
    assert [value for name, value in manager.calls if name == "search"] == [1, 3, 4]
    assert [value for name, value in manager.calls if name == "add"] == [1, 3, 4]


def test_the_file_with_both_is_taken_when_only_the_second_has_no_release_of_its_own() -> None:
    manager = _Doubles(found={1, 3}, doubles={1})
    state, _removed = _run(manager, local=[], total=3)
    assert state["status"] == "done"
    assert [value for name, value in manager.calls if name == "titles"] == [
        ("[Grp] Show - 01-02",),
        ("[Grp] Show - 03",),
    ]


def test_single_files_are_preferred_when_both_have_one() -> None:
    manager = _Doubles(found={1, 2, 3}, doubles={1})
    state, _removed = _run(manager, local=[], total=3)
    assert state["status"] == "done"
    assert [value for name, value in manager.calls if name == "titles"] == [
        ("[Grp] Show - 01",),
        ("[Grp] Show - 02",),
        ("[Grp] Show - 03",),
    ]


def test_an_episode_nobody_released_still_downloads_nothing() -> None:
    manager = _Doubles(found={4}, doubles={1})
    state, _removed = _run(manager, local=[], total=4)
    assert state["status"] == "failed"
    assert _statuses(state) == [(1, "skipped"), (2, "skipped"), (3, "missing"), (None, "error")]


def _library(tmp_path: Path, names: list[str], *, state: str = "ready", **anime):
    api = make_api(tmp_path)
    values = {"title": "Show", "status": "PLANNING", "episodes": 4, "media_status": "FINISHED", "progress": 0}
    api.manager.db.upsert_anime(LibraryAnime(media_id=SHOW, **{**values, **anime}))
    videos = {}
    for name in names:
        video = (tmp_path / f"{name}.mkv").resolve()
        video.write_bytes(b"video")
        subtitle = video.with_suffix(".srt")
        subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nはい\n", encoding="utf-8")
        api.manager.db.upsert_episode(
            LibraryEpisode(
                media_id=SHOW,
                title="Show",
                episode=int(name.split(" - ")[1][:2]),
                video_path=video,
                subtitle_path=subtitle,
                state=state,
            )
        )
        videos[name] = video
    return api, videos


def test_a_double_in_the_library_is_two_local_episodes(tmp_path: Path) -> None:
    api, _videos = _library(tmp_path, ["Show - 01-02", "Show - 03", "Show - 04"])
    anime = api.manager.db.get_anime(SHOW)
    assert api._planning_local_episodes(anime, 4) == [1, 2, 3, 4]
    assert api._watching_download_not_needed(SHOW)  # nothing is missing: no season pack
    assert api.manager._anime_is_fully_ready(anime)


def test_an_airing_title_waits_for_nothing_when_the_double_holds_the_next_episode(tmp_path: Path) -> None:
    api, _videos = _library(tmp_path, ["Show - 01-02"], media_status="RELEASING", progress=1)
    assert api._watching_download_not_needed(SHOW)
    api.manager.db.upsert_anime(
        LibraryAnime(
            media_id=SHOW, title="Show", status="CURRENT", episodes=4, media_status="RELEASING", progress=2
        )
    )
    assert not api._watching_download_not_needed(SHOW)


def test_the_episode_after_a_double_is_ready_before_playback(tmp_path: Path) -> None:
    api, videos = _library(tmp_path, ["Show - 01-02", "Show - 03"], status="CURRENT")
    api.manager.remember_ready_before_playback(videos["Show - 01-02"])
    states = {
        number: api.manager.db.get_state(f"ready_notification:episode:{SHOW}:{number}", "")
        for number in (2, 3)
    }
    assert states == {2: "", 3: READY_BEFORE_PLAYBACK}


def test_the_second_number_finds_the_file(tmp_path: Path) -> None:
    api, videos = _library(tmp_path, ["Show - 01-02", "Show - 03"], status="CURRENT")
    found = [
        row
        for row in api.global_media_search("show 2", 40)
        if row.get("kind") == "episode" and row.get("episode") == 2
    ]
    assert [row["video_path"] for row in found] == [str(videos["Show - 01-02"])]
    report = api.manager.diagnose_episode(SHOW, 2)
    assert "Show - 01-02.mkv" in str(report)


def test_an_episodes_own_file_wins_over_one_that_also_holds_it() -> None:
    def row(first: int, last: int | None = None) -> LibraryEpisode:
        return LibraryEpisode(
            media_id=1,
            title="Show",
            episode=first,
            video_path=Path(f"/{first}-{last}.mkv"),
            media_episode_end=last,
        )

    double, own = row(1, 2), row(2)
    assert list(double.held_episodes) == [1, 2] and list(own.held_episodes) == [2]
    assert file_of_episode([double, own], 2) is own
    assert file_of_episode([double], 2) is double
    assert file_of_episode([double, own], 3) is None
    assert not LibraryEpisode(media_id=1, title="Film", episode=None, video_path=Path("/f.mkv")).held_episodes
