"""Release names read in several threads at once, and names whose last word is a dash.

* anitopy keeps the name it is reading in class attributes. The library scan, a Nyaa search and
  the window's calls read names in threads of their own, so two names read at the same moment
  mixed their words ("Show A - 07" came out as "Other Z" episode 11), and the cache of
  parse_release_name kept the wrong answer until Pudge was restarted.
* "Show - S01E05 - .mkv" (a renamer's pattern with no episode title) never came back from
  anitopy: one such file held the scan of the library, one such release a search.
Invented names only.
"""

from __future__ import annotations

import threading
import time

import pytest

from pudge import release_parser


def test_one_name_is_read_at_a_time(monkeypatch) -> None:
    inside, most = [], []

    class Reader:
        @staticmethod
        def parse(name: str) -> dict:
            inside.append(name)
            most.append(len(inside))
            time.sleep(0.01)
            inside.remove(name)
            return {"anime_title": name.split(" - ")[0], "episode_number": name[-2:]}

    monkeypatch.setattr(release_parser, "_anitopy", Reader)
    read = release_parser.parse_release_name.__wrapped__
    found = {}
    names = [f"Show {letter} - 0{number}" for letter, number in zip("ABCDEF", range(1, 7))]
    threads = [
        threading.Thread(target=lambda name=name: found.update({name: read(name).episode})) for name in names
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert max(most) == 1
    assert found == {name: int(name[-1]) for name in names}


@pytest.mark.skipif(not release_parser.anitomy_available(), reason="anitopy is not installed")
@pytest.mark.parametrize(
    "name", ["Show - S01E05 - .mkv", "[Group] Show - 05 -", "Show - 05_-_.srt", "Show 05 –.ass"]
)
def test_a_dash_as_the_last_word_ends(name: str) -> None:
    found = []
    # In a thread of its own: this test fails instead of never ending.
    reader = threading.Thread(
        target=lambda: found.append(release_parser.parse_release_name.__wrapped__(name)), daemon=True
    )
    reader.start()
    reader.join(10)
    assert [(release.title, release.episode) for release in found] == [("Show", 5)]


@pytest.mark.skipif(not release_parser.anitomy_available(), reason="anitopy is not installed")
def test_episode_titles_are_read_as_before() -> None:
    read = release_parser.parse_release_name.__wrapped__
    assert read("Show - S01E05 - The Long Way -.mkv").episode_title == "The Long Way"
    assert read("[Group] Show - 05 - The Long Way [1080p].mkv").episode_title == "The Long Way"
    assert read("Show - 05 - [1080p].mkv").episode_title == ""
