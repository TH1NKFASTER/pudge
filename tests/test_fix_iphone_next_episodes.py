"""The score of the episodes a phone may ask for next (iphone_next): how close an episode is to
the last one begun, how lately the title was played, and whether on a phone. Nobody asks for an
episode while the one two before it was not begun."""

from __future__ import annotations

import time

import pytest

from pudge.database import Database
from pudge.iphone_next import ranked, recent_plays

NOW = 1_800_000_000.0
DAY = 86400.0


class Shows:
    def __init__(self, path) -> None:
        self.db = Database(path)
        self.titles: list[dict] = []
        self.asks: dict[int, dict] = {}
        with self.db.connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS iphone_devices(id TEXT PRIMARY KEY)")
            conn.execute("INSERT INTO iphone_devices(id) VALUES('phone')")

    def title(self, *numbers, progress=0, status="CURRENT", came=0.0, positions=(), doubles=()) -> int:
        """A title the phone lists with these episodes; episode ids: 100 x media id + number."""
        media_id = len(self.titles) + 1
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO anime(media_id,title,status,progress,updated_at) VALUES(?,?,?,?,0)",
                (media_id, f"Show {media_id}", status, progress),
            )
            for number in numbers:
                conn.execute(
                    "INSERT INTO episodes(id,media_id,title,episode,video_path,downloaded_at,updated_at) "
                    "VALUES(?,?,'',?,?,?,0)",
                    (100 * media_id + number, media_id, number, f"/{media_id}/{number}", came or None),
                )
        items = [
            {
                "id": 100 * media_id + number,
                "number": number,
                "position": 60.0 if number in positions else 0.0,
                **({"numberEnd": number + 1} if number in doubles else {}),
            }
            for number in numbers
        ]
        self.titles.append({"mediaId": media_id, "progress": progress, "episodes": items})
        return media_id

    def play(self, media_id: int, number: int, *, days=0.0, on="phone") -> None:
        item, at = f"{media_id}:{number}", NOW - days * DAY
        with self.db.connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO consumption_media(media_uuid,kind,current_library_id,created_at,updated_at) "
                "VALUES(?,'anime_episode',?,0,0)",
                (item, item),
            )
            conn.execute(
                "INSERT INTO consumption_sessions(session_id,device_id,activity_group_id,kind,primary_media_uuid,"
                "started_at_utc) VALUES(?,?,'g','anime',?,?)",
                (f"{item}{on}{at}", on, item, at),
            )

    def scores(self) -> dict[int, float]:
        return {item.episode_id: round(item.score, 3) for item in self.ranked()}

    def ranked(self):
        return ranked(self.db, self.titles, self.asks, NOW)


@pytest.fixture
def shows(tmp_path) -> Shows:
    return Shows(tmp_path / "db.sqlite")


def test_the_one_begun_the_next_and_the_one_after_it(shows) -> None:
    show = shows.title(3, 4, 5, 6, 7, progress=2)
    shows.play(show, 2, days=1)
    shows.play(show, 3)
    # 3 is not finished; 6 and 7 wait until 4 and 5 are begun.
    assert shows.scores() == {103: 1.0, 104: 0.9, 105: 0.5}
    assert [item.number for item in shows.ranked()] == [3, 4, 5]


def test_the_progress_of_anilist_counts_as_begun(shows) -> None:
    show = shows.title(6, 7, 8, 9, progress=5)
    shows.play(show, 2)  # the others were watched elsewhere
    assert shows.scores() == {106: 0.9, 107: 0.5}


def test_a_watched_episode_still_here_is_not_the_one_begun(shows) -> None:
    show = shows.title(1, 2, 3, 4, progress=2)
    shows.play(show, 2)
    assert shows.scores() == {103: 0.9, 104: 0.5}


def test_the_score_halves_every_five_days(shows) -> None:
    show = shows.title(2, 3, progress=1)
    shows.play(show, 1, days=5)
    assert shows.scores() == {102: 0.45, 103: 0.25}


def test_a_title_played_on_the_mac_counts_by_the_share_of_the_phones(shows) -> None:
    show, other = shows.title(2, progress=1), shows.title(9, progress=3)
    for number in (1, 2, 3):
        shows.play(other, number, days=2)
    shows.play(show, 1, on="mac")
    assert shows.scores() == {102: round(0.9 * 0.75, 3)}
    # A phone took an episode of it: its next one is for a phone too.
    shows.asks[show] = {"at": NOW - 5 * DAY, "number": 1, "quality": "original"}
    assert shows.scores() == {102: 0.9}


def test_a_title_begun_on_the_phone_and_gone_on_with_on_the_mac(shows) -> None:
    show = shows.title(3, progress=2)
    shows.play(show, 1, days=1)
    shows.play(show, 2, on="mac")
    assert shows.scores() == {103: round(0.9 * 0.5, 3)}


def test_a_title_nobody_began_counts_from_the_day_it_came(shows) -> None:
    shows.play(99, 1)  # phones play episodes here
    shows.title(2, 3, came=NOW)
    shows.title(2, 3, came=NOW - 5 * DAY)
    shows.title(2, 3, came=NOW, status="PLANNING")
    shows.title(2, 3, came=NOW, status="DROPPED")
    shows.title(2, 3)  # a file that was always there
    assert shows.scores() == {102: 0.2, 202: 0.1, 302: 0.2}


def test_the_first_episode_of_a_title_nobody_began_counts_more(shows) -> None:
    shows.play(99, 1)
    shows.title(1, 2, came=NOW)
    shows.title(1, 2, came=NOW - 5 * DAY, status="PLANNING")
    shows.title(1, came=NOW - 700 * DAY, status="PLANNING")  # it waits as long as it takes
    shows.title(1, 2)
    shows.title(0, 1, came=NOW)  # a prologue is the first one
    shows.title(1, 2, came=NOW, status="DROPPED")
    expected = {101: 0.66, 102: 0.2, 201: 0.48, 202: 0.1, 301: 0.3, 401: 0.3, 500: 0.7, 501: 0.36}
    assert shows.scores() == expected


def test_the_first_episode_waits_behind_what_is_being_watched(shows) -> None:
    new, shown = shows.title(1, 2, came=NOW - 60 * DAY, status="PLANNING"), shows.title(5, 6, progress=4)
    shows.play(shown, 4)
    assert [(item.media_id, item.number) for item in shows.ranked()] == [
        (shown, 5),
        (shown, 6),
        (new, 1),
        (new, 2),
    ]
    # Watched, the title is one like any other.
    shows.play(new, 1, days=1)
    shows.titles[0]["progress"] = 1
    assert [(item.media_id, item.number) for item in shows.ranked()] == [(shown, 5), (new, 2), (shown, 6)]


@pytest.mark.parametrize("positions", [(), (1,)])
def test_a_first_episode_opened_for_a_look_keeps_its_place(shows, positions) -> None:
    shows.play(99, 1)
    shows.title(1, 2, status="PLANNING", positions=positions)
    with shows.db.connect() as conn:
        conn.execute("UPDATE episodes SET playback_updated_at=? WHERE id=101", (NOW - 60 * DAY,))
    assert shows.scores() == {101: 0.3, 102: 0.0}
    shows.play(1, 1)
    assert shows.scores()[101] == 1.0  # begun now


def test_a_title_begun_without_a_word_to_anilist_is_not_a_new_one(shows) -> None:
    show = shows.title(1, 2, 3, 4)
    shows.play(show, 3)
    assert shows.scores() == {103: 1.0, 104: 0.9}
    shows.title(1, 2, came=NOW, progress=1)  # and one watched elsewhere: nobody knows when
    assert shows.scores() == {103: 1.0, 104: 0.9}


def test_no_first_episode_where_no_phone_plays_anything(shows) -> None:
    shows.title(1, 2, came=NOW)
    assert shows.scores() == {}
    shows.play(99, 1, on="mac")
    assert shows.scores() == {}
    shows.asks[99] = {"at": NOW, "number": 1, "quality": "original"}  # the first one taken by a phone
    assert shows.scores() == {101: 0.3}


def test_a_finished_title_counts_only_when_it_is_watched_again(shows) -> None:
    show = shows.title(1, 2, 3, 4, 5, progress=5, status="COMPLETED")
    shows.play(show, 5, days=1)
    assert shows.scores() == {}  # finished yesterday
    shows.play(show, 1)
    assert shows.scores() == {102: 0.9, 103: 0.5}
    shows.titles[0]["episodes"][0]["position"] = 300.0  # and that one is not finished
    assert shows.scores() == {101: 1.0, 102: 0.9, 103: 0.5}


def test_a_file_with_two_episodes(shows) -> None:
    show = shows.title(3, 5, 6, 7, progress=2, doubles=(3,))
    shows.play(show, 3)
    assert shows.scores() == {103: 1.0, 105: 0.5}  # 3-4 begun: 5 is two away
    shows.titles[0]["progress"] = 4
    shows.titles[0]["episodes"] = shows.titles[0]["episodes"][1:]
    assert shows.scores() == {105: 0.9, 106: 0.5}


def test_mpv_knows_what_was_begun_without_statistics(shows) -> None:
    show = shows.title(3, 4, 5, 6, progress=2, positions=(3,))
    with shows.db.connect() as conn:
        conn.execute("UPDATE episodes SET playback_updated_at=? WHERE episode=3", (NOW,))
    assert shows.scores() == {}  # nothing says a phone plays anything here
    shows.asks[show] = {"at": NOW - DAY, "number": 2, "quality": "original"}
    assert shows.scores() == {103: 1.0, 104: 0.9, 105: 0.5}


def test_the_quality_a_phone_takes(shows) -> None:
    first, second = shows.title(2, progress=1), shows.title(2, progress=1)
    shows.play(first, 1)
    shows.play(second, 1)
    assert {item.quality for item in shows.ranked()} == {"original"}
    shows.asks[first] = {"at": NOW - 3 * DAY, "number": 1, "quality": "original"}
    shows.asks[77] = {"at": NOW - DAY, "number": 1, "quality": "saver"}
    assert {item.media_id: item.quality for item in shows.ranked()} == {first: "original", second: "saver"}


def test_the_likeliest_first_over_all_titles(shows) -> None:
    before, lately = shows.title(2, 3, progress=1), shows.title(2, 3, progress=1)
    shows.play(before, 1, days=5)
    shows.play(lately, 1)
    assert [str(item) for item in shows.ranked()] == ["2:2=0.90", "2:3=0.50", "1:2=0.45", "1:3=0.25"]


def test_only_what_was_played_in_the_last_month_and_named_by_the_library(shows) -> None:
    shows.play(1, 1, days=31)
    shows.play(1, 2, days=29)
    with shows.db.connect() as conn:
        conn.execute("UPDATE consumption_media SET current_library_id='' WHERE media_uuid='1:3'")
        assert [(play.number, play.on_phone) for play in recent_plays(conn, NOW)] == [(2, True)]
        conn.execute("DROP TABLE iphone_devices")
        assert recent_plays(conn, NOW) == []


def test_it_is_quick_with_a_big_library(shows) -> None:
    for _ in range(30):
        shows.title(*range(1, 13), came=NOW)
    for media_id in range(1, 31):
        for number in range(1, 6):
            shows.play(media_id, number, days=number / 10)
    began = time.perf_counter()
    assert len(shows.ranked()) == 90
    assert time.perf_counter() - began < 0.5
