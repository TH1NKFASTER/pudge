"""The Mac keeps an episode's copy for the phone only as long as somebody needs it.

13 GB of prepared copies stayed until 16 GB were full, every one of them of an episode that was
on the phone already or watched. Now a copy goes a minute after its episode is on a phone (it
reports each download), two hours after its last use once the episode was watched or left the
library, or when it is made again in seconds, and a re-encode after three unused days. One a
phone downloads or plays now never goes.

A copy takes as much as its episode, a film 30 GB: the Mac did not ask whether the disk has
that. Other copies make room for one a phone waits for; when that is not enough, the phone
says so.
"""

from __future__ import annotations

import json
import os
import sys
import time
import types
from pathlib import Path

import pytest

from test_fix_iphone_prepared_ahead import Library, Tools, library, tools  # noqa: F401 - fixtures
from test_fix_iphone_video_stream import service  # noqa: F401 - fixture

from pudge import disk_space, iphone_ahead, iphone_media

MINUTE, HOUR, DAY = 60, 3600, 86400


def _copy(library: Library, episode: int, *, unused: float = 0.0, name: str = "") -> Path:  # noqa: F811
    """The episode's prepared copy, last used so many seconds ago."""
    folder = library.service.root / "video"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name or episode}.mp4"
    path.write_bytes(b"copy")
    moment = time.time() - unused
    os.utime(path, (moment, moment))
    with library.service.db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO iphone_prepared(source,size,mtime_ns,result) VALUES(?,0,0,?)",
            (f"video:{episode}", json.dumps({"path": str(path)})),
        )
    return path


def _tidy(library: Library) -> set[str]:  # noqa: F811
    """What is left."""
    library.media.tidy_videos()
    return {path.stem for path in (library.service.root / "video").glob("*.mp4")}


def test_a_copy_goes_once_its_episode_is_on_the_phone(library) -> None:  # noqa: F811
    show = library.title(1, 2, 3)
    _copy(library, show[1], unused=2 * MINUTE)
    _copy(library, show[2], unused=10)  # it only just arrived there
    _copy(library, show[3], unused=2 * MINUTE)  # not on the phone
    library.on_phone(show[1], show[2])
    assert _tidy(library) == {str(show[2]), str(show[3])}
    assert any("EVENT iphone.video_prune" in line for line in library.service.api.logger.lines)


def test_an_old_report_does_not_count(library) -> None:  # noqa: F811
    show = library.title(1)
    _copy(library, show[1], unused=DAY)
    library.on_phone(show[1], days=8)
    assert _tidy(library) == {str(show[1])}


@pytest.mark.parametrize("gone", ["watched", "dropped", "removed"])
def test_a_watched_episode_and_one_that_left_the_library_go_after_two_hours(library, gone) -> None:  # noqa: F811
    show = library.title(1, 2)
    _copy(library, show[1], unused=3 * HOUR)
    _copy(library, show[2], unused=HOUR)
    with library.service.db.connect() as conn:
        if gone == "removed":
            conn.execute("DELETE FROM episodes")
        else:
            conn.execute("UPDATE episodes SET state=?", (gone,))
    assert _tidy(library) == {str(show[2])}


def test_a_reencode_stays_three_days_for_a_download_broken_off(library) -> None:  # noqa: F811
    show = library.title(1, 2)
    _copy(library, show[1], unused=4 * DAY)
    _copy(library, show[2], unused=2 * DAY)
    assert _tidy(library) == {str(show[2])}


def test_a_copy_that_is_made_again_in_seconds_does_not(library) -> None:  # noqa: F811
    show = library.title(1, 2, 3, kind="8bit")
    for number, unused in ((1, HOUR), (2, 3 * HOUR), (3, 3 * HOUR)):
        _copy(library, show[number], unused=unused)
    with library.service.db.connect() as conn:  # a smaller copy is always a re-encode
        conn.execute(
            "UPDATE iphone_prepared SET source=source||':smaller' WHERE source=?", (f"video:{show[3]}",)
        )
    # Not looked at yet (ffprobe): not known, so it stays; known at the next look.
    library.media.encodes(show[2], "original", wait=True)
    assert _tidy(library) == {str(show[1]), str(show[3])}


def test_the_copy_made_ahead_stays_while_it_is_wanted(library) -> None:  # noqa: F811
    show = library.title(1, 2)
    library.play(show[1])
    library.ask(show[1])
    library.on_phone(show[1])
    library.settle()
    copy = Path(library.media._prepared_video(show[2])["path"])
    long_ago = time.time() - 5 * DAY
    library.media._video_used.clear()
    for path in (library.service.root / "video").glob("*.mp4"):
        os.utime(path, (long_ago, long_ago))
    library.ahead._settled = None
    library.settle()  # an hourly look
    assert _tidy(library) == {copy.stem}
    # Taken by the phone: it is not needed here any more, and the next look makes nothing again.
    library.on_phone(show[1], show[2])
    library.media._video_used[str(copy)] -= 2 * MINUTE
    assert _tidy(library) == set()
    made = len(library.tools.calls())
    library.settle()
    assert len(library.tools.calls()) == made


def test_one_a_device_downloads_or_plays_now_stays(library) -> None:  # noqa: F811
    show = library.title(1, 2)
    downloaded, played = _copy(library, show[1], unused=HOUR), _copy(library, show[2], unused=HOUR)
    library.on_phone(show[1], show[2])  # the iPad fetches what the iPhone has
    library.media.video_streaming(downloaded, True)
    with library.media._video_lock:
        library.media._streams["s"] = {
            **{"id": "s", "device": "ipad", "episode": show[2], "path": str(played)},
            **{"opened": time.monotonic(), "renewed": time.monotonic(), "requests": 0, "bytes": 0},
        }
        library.media._count_video_hold(str(played), 1)
    library.media._video_used.clear()
    assert _tidy(library) == {str(show[1]), str(show[2])}
    library.media.video_streaming(downloaded, False)
    library.media._video_used[str(downloaded)] -= 2 * MINUTE
    assert _tidy(library) == {str(show[2])}


def test_a_player_closed_for_a_while_finds_its_copy_again(library) -> None:  # noqa: F811
    show = library.title(1)
    library.ask(show[1])
    library.on_phone(show[1])
    path = Path(library.media._prepared_video(show[1])["path"])
    stream = library.media.open_stream(show[1], "ipad")["stream"]["id"]
    library.media.close_stream(stream, "ipad")
    for ago, stays in ((HOUR, True), (3 * HOUR, False)):
        moment = time.time() - ago
        os.utime(path, (moment, moment))
        library.media._video_used[str(path)] = library.media._video_watched[str(path)] = moment
        assert bool(_tidy(library)) is stays


def test_a_file_known_under_two_ids_stays_for_the_one_that_needs_it(library) -> None:  # noqa: F811
    show = library.title(1, 2)
    _copy(library, show[1], unused=HOUR, name="same")
    _copy(library, show[2], unused=HOUR, name="same")
    library.on_phone(show[1])
    assert _tidy(library) == {"same"}


def test_the_phone_gets_an_episode_again_after_its_copy_went(library) -> None:  # noqa: F811
    show = library.title(1)
    library.ask(show[1])
    library.on_phone(show[1])
    library.media._video_used.clear()
    (copy,) = (library.service.root / "video").glob("*.mp4")
    os.utime(copy, (1, 1))
    assert _tidy(library) == set()
    assert library.media.episode(show[1])["state"] == "idle"
    assert library.ask(show[1])["state"] == "ready"


def test_the_background_thread_tidies_at_every_look(library, monkeypatch) -> None:  # noqa: F811
    show = library.title(1, kind="8bit")
    _copy(library, show[1], unused=HOUR)
    library.on_phone(show[1])
    library.idle = False  # also while a video is open in mpv
    monkeypatch.setattr(iphone_ahead, "CHECK_SECONDS", 0.01)
    library.ahead.start()
    deadline = time.monotonic() + 20
    while list((library.service.root / "video").glob("*.mp4")):
        assert time.monotonic() < deadline
        time.sleep(0.02)
    library.ahead.stop()


def test_a_copy_that_cannot_be_removed_is_logged_once(library, monkeypatch) -> None:  # noqa: F811
    show = library.title(1)
    _copy(library, show[1], unused=HOUR)
    library.on_phone(show[1])

    def refused(self, **_kwargs):
        raise PermissionError("Operation not permitted")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", refused)
        for _ in range(3):
            library.media.tidy_videos()
    lines = [line for line in library.service.api.logger.lines if "iphone.video_prune" in line]
    assert len(lines) == 1 and "Operation not permitted" in lines[0]
    assert _tidy(library) == set()


# ------------------------------------------------------------------------ room on the disk
class Disk:
    """A disk of ``size`` bytes with the prepared copies on it, 4 bytes each."""

    def __init__(self, library: Library, monkeypatch, *, size: int, needs: int) -> None:  # noqa: F811
        self.folder = library.service.root / "video"
        self.size = size
        monkeypatch.setattr(iphone_media, "_VIDEO_FREE_BYTES", 0)
        monkeypatch.setattr(disk_space, "available_bytes", lambda _path: self.free())
        monkeypatch.setattr(library.media, "copy_bytes", lambda _episode, _quality: needs)

    def free(self) -> int:
        return self.size - sum(path.stat().st_size for path in self.folder.glob("*.mp4"))


def test_a_film_gets_its_room_from_the_copies_nobody_is_expected_to_ask_for(library, monkeypatch) -> None:  # noqa: F811
    show, other, film = library.title(1, 2, 3), library.title(1, 2, status="PLANNING"), library.title(1)
    library.play(show[1])
    library.on_phone(show[1])
    likely, less = _copy(library, show[2], unused=9 * HOUR), _copy(library, show[3], unused=9 * HOUR)
    older, newer = _copy(library, other[1], unused=8 * HOUR), _copy(library, other[2], unused=HOUR)
    library.wanted()  # the plan: 2, then 3
    disk = Disk(library, monkeypatch, size=20, needs=12)
    library.media._make_room(film[1], "original")
    # 4 bytes were free: two copies more had to go, the longest unused one first.
    assert disk.free() == 12
    assert not older.exists() and not newer.exists() and less.exists() and likely.exists()
    disk.size = 24
    library.media.copy_bytes = lambda _episode, _quality: 20
    library.media._make_room(film[1], "original")
    assert likely.exists() and not less.exists()  # then the least likely of those made ahead
    assert any("reason=room" in line for line in library.service.api.logger.lines)


def test_enough_room_leaves_everything(library, monkeypatch) -> None:  # noqa: F811
    show = library.title(1, 2)
    copy = _copy(library, show[1], unused=HOUR)
    Disk(library, monkeypatch, size=20, needs=16)
    library.media._make_room(show[2], "original")
    assert copy.exists()


def test_the_phone_hears_that_a_film_does_not_fit(library, monkeypatch) -> None:  # noqa: F811
    film, show = library.title(1, name="Film"), library.title(1, 2)
    downloaded = _copy(library, show[1], unused=HOUR)
    just_asked = _copy(library, show[2], unused=5)
    library.media.video_streaming(downloaded, True)
    library.media._video_used.clear()
    Disk(library, monkeypatch, size=10, needs=30 * 1024**3)
    library.media.prepare_episode(film[1])
    state = library.wait(film[1], "failed")
    assert "it takes 30.0 GB, 0.0 GB are free" in state["message"] and "smaller copy" in state["message"]
    assert downloaded.exists() and just_asked.exists()  # on their way to a phone
    assert library.tools.calls() == []


def test_a_disk_that_does_not_say_is_tried(library, monkeypatch) -> None:  # noqa: F811
    show = library.title(1)
    monkeypatch.setattr(disk_space, "available_bytes", lambda _path: None)
    assert library.ask(show[1])["state"] == "ready"


def test_what_macos_frees_when_needed_counts_as_free(tmp_path, monkeypatch) -> None:
    asked = []

    class NSURL:
        def __init__(self, path: str) -> None:
            self.path = path

        @staticmethod
        def fileURLWithPath_(path: str) -> "NSURL":
            return NSURL(path)

        def getResourceValue_forKey_error_(self, _value, key, _error):
            asked.append((self.path, key))
            return answer

    foundation = types.ModuleType("Foundation")
    foundation.NSURL = NSURL
    foundation.NSURLVolumeAvailableCapacityForImportantUsageKey = "important"
    monkeypatch.setitem(sys.modules, "Foundation", foundation)
    monkeypatch.setattr(disk_space, "volume_usage", lambda _path: (1000, 100))
    for answer, expected in (((True, 700, None), 700), ((True, 0, None), 100), ((False, None, "no"), 100)):
        assert disk_space.available_bytes(tmp_path / "not" / "there") == expected
    assert asked[0] == (str(tmp_path), "important")
    monkeypatch.setitem(sys.modules, "Foundation", None)  # not a Mac
    assert disk_space.available_bytes(tmp_path) == 100
    monkeypatch.setattr(disk_space, "volume_usage", lambda _path: None)
    assert disk_space.available_bytes(tmp_path) is None
