"""User: "black clover субтитры начале немного опаздывают" (Black Clover 2nd Season E10).

The nine lines before the opening came 2.1 s late; the rest of the episode was right. The
file's first cue is a music mark over the cold open's own music ("♬～" 0:02-0:12) and its
opening has no marks (a 92 s gap after the block), so no cold open was found at all: the gap
shape gave up on a song line before the first dialogue line. It is skipped now.

Found, the block still stayed: its transcript over the music was no text at all, the speech
onsets few, and the English track's evidence counts only from 2 s on against every clock
nearer than that. Back on the source file's own clock (a TV cold open keeps its file times)
the English track is enough from 1 s on when it reads the block clearly better than every
clock near the current one (on the file: 1 of 9 lines -> 5, onsets 0 -> 3, moved 1.75 s
earlier, beside the English lines' usual lead). Invented data only.
"""

from __future__ import annotations

import random

from pudge.pipeline_cache import pipeline_steps_version
from pudge.subtitles import cold_open

LEAD = -0.32  # the English track starts this much before the Japanese lines
LATE = 2.0  # the cold open on the output's clock, against its right one


def _episode(late: float = LATE, *, seed: int = 4):
    rng = random.Random(seed)
    true = [12.4, 15.75, 19.1, 22.7, 27.4, 33.4, 37.4, 47.5, 62.1]
    block = [(t + late, t + late + 2.5, f"冒頭の台詞{i}") for i, t in enumerate(true)]
    body, t = [], 161.0
    for k in range(150):
        body.append((round(t, 2), round(t + 2.0, 2), f"本編の台詞{k}"))
        t += rng.uniform(2.5, 5.0)
    music = (4.0 + late, 14.0 + late, "♬～")
    output = [music, *block, *body]
    # The source file: the cold open on its right clock, the episode 9.8 s later (a TV file).
    source_times = {0: (4.0, 14.0)}
    source_times.update({1 + i: (t, t + 2.5) for i, t in enumerate(true)})
    source_times.update({10 + k: (s + 9.8, e + 9.8) for k, (s, e, _text) in enumerate(body)})
    # Few onsets over the music (3 of the 9 lines), every line of the episode after it.
    onsets = sorted(
        [true[i] + 0.1 for i in (2, 4, 7)]
        + [c[0] + 0.1 for c in body]
        + [rng.uniform(0.0, 700.0) for _ in range(80)]
    )
    english = sorted([true[i] + LEAD for i in (0, 1, 3, 5, 8)] + [c[0] + LEAD for c in body])
    return output, true, onsets, english, source_times


def test_a_music_mark_before_the_first_line_does_not_hide_the_cold_open() -> None:
    output, _true, _onsets, _english, _source = _episode()
    assert cold_open.head_block(output) == (list(range(1, 10)), 10)
    # A song mark after a line still ends the block there (the song shape decides).
    marked = [*output[:4], (30.0, 90.0, "♪～"), *output[4:]]
    assert cold_open.head_block(marked) == ([1, 2, 3], 5)


def test_back_on_the_file_clock_by_the_english_track_and_the_onsets() -> None:
    output, true, onsets, english, source = _episode()
    moved, info = cold_open.check_cold_open(output, onsets, None, english, source)
    assert info["applied"] is True and info["evidence"] == "reference"
    assert info["source_shift_seconds"] == -LATE and info["head_kind"] == "gap"
    assert abs(info["shift_seconds"] + LATE) <= 0.25
    assert all(abs(moved[1 + i][0] - t) <= 0.25 for i, t in enumerate(true))
    assert moved[10:] == output[10:]
    # Its music mark before the first line moved with it (review round 12).
    assert abs(moved[0][0] - (output[0][0] + info["shift_seconds"])) < 1e-6


def test_a_transcript_without_text_there_does_not_stop_it() -> None:
    output, true, onsets, english, source = _episode()
    _moved, info = cold_open.check_cold_open(output, onsets, lambda cues: 0.11, english, source)
    assert info["applied"] is True and abs(info["shift_seconds"] + LATE) <= 0.25


def test_off_the_file_clock_two_seconds_still_need_the_far_rule() -> None:
    output, _true, onsets, english, _source = _episode()
    # Without the source times the file's own clock is unknown: a 2 s move needs the
    # reference to beat every nearer clock, which it does not here.
    _moved, info = cold_open.check_cold_open(output, onsets, None, english, None)
    assert info["applied"] is False and info["reason"] == "current_clock_kept"


def test_a_cold_open_on_the_right_clock_stays() -> None:
    output, _true, onsets, english, _source = _episode(late=0.0)
    source = {index: (start, end) for index, (start, end, _text) in enumerate(output[:10])}
    source.update({index: (output[index][0] + 2.0, output[index][1] + 2.0) for index in range(1, 10)})
    # The file's clock 2 s later than the right one: the evidence reads the block where it is.
    _moved, info = cold_open.check_cold_open(output, onsets, None, english, source)
    assert info["applied"] is False


def test_the_new_version_prepares_episodes_again() -> None:
    assert cold_open.VERSION >= "cold-open-4"
    assert cold_open.VERSION in pipeline_steps_version()
