"""A cold open made mostly of gasps and cries is read on the lines a translation carries.

FX Senshi Kurumi-chan E12: AT-X lines on a Crunchyroll file that opens on a 5 s notice card.
The episode after the opening was right (-36.5 s), its cold open 5 s early: 11 lines, 7 of
them gasps, laughs and cries the English track leaves out. That track had all 3 spoken lines
5 s later and the speech onsets 9 of the 11, but the check wanted the track on half of the 11.
Invented data only.
"""

from __future__ import annotations

import random

from pudge.subtitles import cold_open

LEAD = 0.2  # the English track starts 0.2 s after the Japanese lines here
SPOKEN = {0: "ほら　見てよ！", 1: "こんなに拾えたよ！", 9: "どうして…。"}
VOCAL = [
    "ふふっ　ふふっ…。",
    "わっ…",
    "はっ…。",
    "ハーッ…　ハーッ…。",
    "あっ…。",
    "えっ…。",
    "な…。",
    "ぐっ…　ぐっ…。",
]
TRUE = [6.0, 8.9, 11.7, 13.3, 20.7, 22.8, 29.7, 36.4, 40.4, 42.7, 44.6]


def _texts(spoken_everywhere: bool = False) -> list[str]:
    vocal = iter(VOCAL)
    return [
        SPOKEN[i] if i in SPOKEN else (f"台詞の続き{i}" if spoken_everywhere else next(vocal))
        for i in range(len(TRUE))
    ]


def _episode(shift: float, texts: list[str]):
    cues = [(t + shift, t + shift + 2.0, text) for t, text in zip(TRUE, texts)]
    # The opening is a gap of 97 s (no music marks), then the episode on its own clock.
    t = 142.0
    for i in range(120):
        cues.append((t, t + 2.0, f"本編の台詞{i}"))
        t += 4.0
    return cues


def _onsets(starts, seed: int = 5):
    rng = random.Random(seed)
    return sorted([t + 0.1 for t in starts] + [rng.uniform(50.0, 700.0) for _ in range(60)])


def _english(output, spoken=tuple(SPOKEN)):
    body = [c[0] for c in output[len(TRUE) :]]
    # A notice card opens the file: five lines at 0 s, none of them the cold open's.
    return sorted([0.0] * 5 + [TRUE[i] + LEAD for i in spoken] + [t + LEAD for t in body])


def test_the_spoken_lines_and_the_onsets_move_a_cold_open_of_gasps() -> None:
    output = _episode(-5.0, _texts())
    onsets = _onsets(TRUE + [c[0] for c in output[len(TRUE) :]])
    moved, info = cold_open.check_cold_open(output, onsets, None, _english(output))
    assert int(cold_open.VERSION.rpartition("-")[2]) >= 6
    assert info["applied"] is True and info["evidence"] == "reference"
    assert info["shift_seconds"] == 5.0 and info["spoken_lines"] == 3 and info["reference_hits_moved"] == 3
    assert [round(c[0], 3) for c in moved[: len(TRUE)]] == TRUE
    assert moved[len(TRUE) :] == output[len(TRUE) :]


def test_spoken_lines_the_track_leaves_out_still_count() -> None:
    # The same block with words in place of the gasps: 3 of 11 lines on the track stay too few.
    output = _episode(-5.0, _texts(spoken_everywhere=True))
    onsets = _onsets(TRUE + [c[0] for c in output[len(TRUE) :]])
    _moved, info = cold_open.check_cold_open(output, onsets, None, _english(output))
    assert info["applied"] is False and info["spoken_lines"] == len(TRUE)


def test_onsets_on_fewer_than_half_the_lines_keep_it() -> None:
    output = _episode(-5.0, _texts())
    # The speech starts on the spoken lines only (4 of 11 with one gasp).
    onsets = _onsets([TRUE[i] for i in (0, 1, 2, 9)] + [c[0] for c in output[len(TRUE) :]])
    _moved, info = cold_open.check_cold_open(output, onsets, None, _english(output))
    assert info["applied"] is False


def test_a_cold_open_on_the_right_clock_stays() -> None:
    output = _episode(0.0, _texts())
    onsets = _onsets(TRUE + [c[0] for c in output[len(TRUE) :]])
    _moved, info = cold_open.check_cold_open(output, onsets, None, _english(output))
    assert info["applied"] is False and info["reason"] == "current_clock_kept"


def test_what_reads_as_a_vocalization() -> None:
    for text in (
        "はっ…。",
        "ハーッ…　ハーッ…　ハーッ…。",
        "ぐっ…　ぐっ…",
        "わっ…))",
        "ふふっ　ふふっ…。",
        "えっ？",
    ):
        assert cold_open._vocalization(text), text
    for text in ("どうして…。", "見て！", "こんなに拾えたよ！", "きゃあっ！", "", "…", "ＯＫ"):
        assert not cold_open._vocalization(text), text
