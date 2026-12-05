"""Read-along on the iPhone: no word passes without its highlight.

Listening to a light novel, words seemed skipped (a 1-volume audit of the phone's document):
* names and other text the dictionary has no word for (ルーデウス, シルフィ, フィットア, フヒッ,
  一〇〇: 1.9 % of the text, hundreds of times a volume) were never highlighted: the highlight
  stayed on the word before while the narrator said them. Now the spoken text between the
  reader's words is a word too (wordId 0: nothing to tap);
* the aligner put a few words in a fraction of a second beside a hold of seconds (52 steps
  faster than 16 characters a second in a volume): they flashed by. They now take the hold's
  time at a reading pace;
* a chapter's title was read during the last hold of the chapter before and flashed by at
  the chapter's start (第一話「もしかして：異世界」 for 0.07 s): the chapter now starts there.
The document's version is in the iPhone's cache key, so the phone gets the new one.
Invented text and anchors.
"""

from __future__ import annotations

from media_tools import requires_ffmpeg

from pudge import read_along


def test_text_between_the_readers_words_is_a_word_too() -> None:
    line = "俺はルーデウス・グレイラット。"
    rows = read_along.spoken_gaps(line, [[0, 1, 5, 0, 1], [1, 2, 6, 0, 1]])
    assert rows == [[0, 1, 5, 0, 1], [1, 2, 6, 0, 1], [2, 7, 0, 0, 0], [8, 14, 0, 0, 0]]
    # Punctuation is silent; a character outside the BMP counts two UTF-16 units.
    assert read_along.spoken_gaps("「フヒッ」", []) == [[1, 4, 0, 0, 0]]
    assert read_along.spoken_gaps("𠮷野家", [[2, 4, 9, 0, 0]]) == [[0, 2, 0, 0, 0], [2, 4, 9, 0, 0]]
    assert read_along.spoken_gaps("……！", []) == []
    # An invisible character is no word of its own (the highlight blinked off on it): inside
    # a run it belongs to the run, alone it is left out.
    assert read_along.spoken_gaps("彼は\u200bそう", [[0, 1, 3, 0, 0]]) == [[0, 1, 3, 0, 0], [1, 5, 0, 0, 0]]
    assert read_along.spoken_gaps("\u200b", []) == []


def test_a_burst_beside_a_hold_takes_the_holds_time() -> None:
    # 14 characters in half a second, then six seconds without a character.
    after = read_along.smooth_anchors([[0, 0], [1000, 8], [1500, 22], [7500, 22], [9000, 34]])
    assert after == [[0, 0], [1000, 8], [2556, 22], [7500, 22], [9000, 34]]
    # A hold, then the burst.
    before = read_along.smooth_anchors([[0, 0], [1000, 8], [7000, 8], [7500, 22], [9000, 34]])
    assert before == [[0, 0], [1000, 8], [5944, 8], [7500, 22], [9000, 34]]
    # An even pace and a real pause between sentences stay as they are.
    even = [[0, 0], [1000, 8], [2000, 16], [5000, 16], [6000, 24]]
    assert read_along.smooth_anchors(even) == even
    # The chapter's opening hold (the part's name read before the prose) stays.
    opening = [[0, 0], [3000, 0], [3400, 8], [5000, 20]]
    assert read_along.smooth_anchors(opening) == opening


def test_a_chapter_title_read_in_the_hold_before_starts_the_chapter_there() -> None:
    chapters = [
        {"startMs": 0, "endMs": 7500, "anchors": [[0, 0], [1000, 8], [1100, 10], [7500, 10]]},
        {"startMs": 7500, "endMs": 20000, "anchors": [[7500, 0], [7900, 14], [20000, 100]]},
    ]
    read_along.hand_over_titles(chapters)
    # The 14 characters at a reading pace (9 a second) before the words after them.
    assert (
        chapters[0]["anchors"] == [[0, 0], [1000, 8], [1100, 10], [6344, 10]] and chapters[0]["endMs"] == 6344
    )
    assert chapters[1]["anchors"][0] == [6344, 0] and chapters[1]["startMs"] == 6344
    # 30 s of music between chapters: the next chapter does not start 30 s early.
    music = [
        {"startMs": 0, "endMs": 40000, "anchors": [[0, 0], [9000, 80], [10000, 90], [40000, 90]]},
        {"startMs": 40000, "endMs": 60000, "anchors": [[40000, 0], [40300, 12], [60000, 100]]},
    ]
    read_along.hand_over_titles(music)
    assert music[1]["startMs"] == 38967 and music[0]["endMs"] == 38967
    # A chapter that starts at an even pace keeps its start.
    calm = [
        {"startMs": 0, "endMs": 7500, "anchors": [[0, 0], [1000, 8], [1100, 10], [7500, 10]]},
        {"startMs": 7500, "endMs": 20000, "anchors": [[7500, 0], [9500, 14], [20000, 100]]},
    ]
    read_along.hand_over_titles(calm)
    assert calm[1]["startMs"] == 7500 and calm[0]["anchors"][-1] == [7500, 10]


@requires_ffmpeg
def test_the_phone_fetches_the_new_document(tmp_path) -> None:
    from pudge.database import Database
    from pudge.iphone_service import IPhoneService
    from test_iphone_read_along import _setup

    service = IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")
    _setup(service, tmp_path)
    service.refresh_catalog()
    assert service.catalog()["items"][0]["readAlong"]
    with service.db.connect() as conn:
        keys = [
            row[0]
            for row in conn.execute("SELECT source FROM iphone_prepared WHERE source LIKE 'readalong%'")
        ]
    # A document prepared before this version is not reused.
    assert keys and all(key.startswith(f"readalong:v{read_along.DOCUMENT_VERSION}:") for key in keys)
