"""The cold open's clock is also read off the video's own non-Japanese track.

Bench (base-nov26, region audit): Kami wa Game ni Ueteiru. E3, Eiyuu-ou E5 and Bukiyou na
Senpai. E8 kept cold opens 9-10 s early, Yojouhan Shinwa Taikei E6 5 s early, without a
Japanese transcript (the check needed one), while the English track's lines agreed with the
speech on the right clock; Yojouhan Shinwa Taikei E9 (32 lines before the opening) and
Jii-san Baa-san Wakagaeru E10 (31) had blocks longer than the check took. In dense
dialogue few lines start after a pause (Yojouhan Shinwa Taikei E6: onsets on 10 of 23 lines,
the English track on 16), and a cold open's English lines can lead it a little differently
from the episode's (Eiyuu-ou E5): the two witnesses are weighed together now. Invented data
only.
"""

from __future__ import annotations

import random
from pathlib import Path

from pudge import syncing
from pudge.subtitles import cold_open

LEAD = 0.2  # the English track starts 0.2 s after the Japanese lines here


def _episode(cold_shift: float, cold_lines: int = 6):
    true = [12.0 + 3.5 * i for i in range(cold_lines)]
    cues = [(t + cold_shift, t + cold_shift + 2.0, f"冒頭の台詞{i}") for i, t in enumerate(true)]
    start = true[-1] + 12.0
    cues += [(start + 15.0 * k, start + 14.0 + 15.0 * k, "♪～") for k in range(5)]
    t = start + 80.0
    for i in range(120):
        cues.append((t, t + 2.0, f"本編の台詞{i}"))
        t += 4.0
    return cues, true


def _speech(true_starts, seed: int = 3):
    rng = random.Random(seed)
    noise = [rng.uniform(0.0, 700.0) for _ in range(120)]
    return sorted([t + 0.1 for t in true_starts] + noise)


def _english(true_starts):
    return sorted(t + LEAD for t in true_starts)


def _setup(cold_shift: float, cold_lines: int = 6):
    output, true = _episode(cold_shift, cold_lines)
    episode = [c[0] for c in output[cold_lines + 5 :]]
    return output, true, _speech(true + episode), _english(true + episode)


def test_without_a_transcript_the_reference_track_and_the_speech_move_it_ten_seconds() -> None:
    output, true, onsets, english = _setup(-9.75)
    moved, info = cold_open.check_cold_open(output, onsets, None, english)
    assert info["applied"] is True and info["reason"] == "reference_and_onsets_agree"
    assert info["shift_seconds"] == 9.75 and info["evidence"] == "reference"
    assert info["reference_lead_seconds"] == LEAD
    assert [round(c[0], 3) for c in moved[:6]] == true
    assert moved[6:] == output[6:]


def test_neither_a_transcript_nor_a_reference_track_moves_nothing() -> None:
    output, _true, onsets, _english_starts = _setup(-9.75)
    _moved, info = cold_open.check_cold_open(output, onsets, None, ())
    assert info["applied"] is False and info["reason"] == "no_transcript"


def test_a_cold_open_on_the_right_clock_stays() -> None:
    output, _true, onsets, english = _setup(0.0)
    _moved, info = cold_open.check_cold_open(output, onsets, None, english)
    assert info["applied"] is False and info["reason"] == "current_clock_kept"


def test_the_reference_alone_does_not_move_it() -> None:
    output, true, _onsets, english = _setup(-5.0)
    # The speech onsets sit where the lines are now: the reference has no onset support.
    onsets = _speech([c[0] for c in output])
    _moved, info = cold_open.check_cold_open(output, onsets, None, english)
    assert info["applied"] is False


def test_a_transcript_that_reads_the_reference_clock_worse_keeps_it() -> None:
    output, true, onsets, english = _setup(-5.0)
    current = [c[0] for c in output[:6]]

    def score(cues):  # the transcript sides with the current clock
        return sum(1.0 if abs(c[0] - s) <= 1.0 else 0.3 for c, s in zip(cues, current)) / len(cues)

    _moved, info = cold_open.check_cold_open(output, onsets, score, english)
    assert info["applied"] is False


def test_a_long_cold_open_is_checked_too() -> None:
    output, true, onsets, english = _setup(-5.0, cold_lines=32)
    moved, info = cold_open.check_cold_open(output, onsets, None, english)
    assert info["applied"] is True and info["lines"] == 32 and info["shift_seconds"] == 5.0
    assert [round(c[0], 3) for c in moved[:32]] == true


def test_the_sync_step_reads_the_video_track_of_a_speech_clocked_result(tmp_path: Path, monkeypatch) -> None:
    reference = tmp_path / "reference.en.srt"
    reference.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nHi\n\n2\n00:00:05,500 --> 00:00:06,000\nYes\n", "utf-8"
    )
    calls = []

    def extract(video, cache_dir, **kwargs):
        calls.append(video)
        return reference, {"status": "extracted"}

    monkeypatch.setattr(syncing, "extract_embedded_timing_reference", extract)
    video = tmp_path / "video.mkv"
    assert syncing._cold_open_reference_starts(video, {}, tmp_path, []) == [1.0, 5.5]
    assert calls == [video]
    # The track the result was timed to comes first, without another extraction.
    assert syncing._cold_open_reference_starts(video, {}, tmp_path, [3.0]) == [3.0]
    assert calls == [video]


def test_dense_dialogue_moves_on_a_strong_track_with_onsets_on_fewer_lines() -> None:
    output, true = _episode(-5.0, cold_lines=24)
    body = [c[0] for c in output[24 + 5 :]]
    # A fast exchange: 10 of the 24 lines start after a pause.
    onsets = _speech([t for i, t in enumerate(true) if i % 12 < 5] + body)
    moved, info = cold_open.check_cold_open(output, onsets, None, _english(true + body))
    assert info["applied"] is True and info["evidence"] == "reference"
    assert info["shift_seconds"] == 5.0 and info["onset_hits_moved"] < 12  # under half
    assert [round(c[0], 3) for c in moved[:24]] == true
    # Onsets on fewer than about a third of the lines are no witness.
    onsets = _speech([t for i, t in enumerate(true) if i % 12 < 3] + body)
    _moved, info = cold_open.check_cold_open(output, onsets, None, _english(true + body))
    assert info["applied"] is False


def test_the_track_may_lead_the_cold_open_differently_from_the_episode() -> None:
    output, true, onsets, _english_starts = _setup(-9.75, cold_lines=12)
    body = [c[0] for c in output[12 + 5 :]]
    # The cold open's English lines come 0.75 s later than the episode's lead says.
    english = sorted([t + LEAD + 0.75 for t in true] + [t + LEAD for t in body])
    moved, info = cold_open.check_cold_open(output, onsets, None, english)
    assert info["applied"] is True and info["shift_seconds"] == 10.0
    assert all(abs(c[0] - t) <= 0.3 for c, t in zip(moved[:12], true))


def test_a_track_on_fewer_than_half_the_lines_does_not_move_it() -> None:
    output, true = _episode(-9.75, cold_lines=18)
    body = [c[0] for c in output[18 + 5 :]]
    onsets = _speech(true + body)
    english = _english([t for i, t in enumerate(true) if i % 9 < 4] + body)  # 8 of 18
    _moved, info = cold_open.check_cold_open(output, onsets, None, english)
    assert info["applied"] is False


def test_the_track_does_not_move_a_block_less_than_two_seconds() -> None:
    rng = random.Random(11)
    true, t = [], 12.0
    for _ in range(8):
        true.append(round(t, 2))
        t += rng.uniform(2.3, 4.6)
    output, _true = _episode(0.0)
    output = [(s - 1.5, s + 0.5, f"冒頭の台詞{i}") for i, s in enumerate(true)] + output[6:]
    body = [c[0] for c in output[8 + 5 :]]
    _moved, info = cold_open.check_cold_open(output, _speech(true + body), None, _english(true + body))
    assert info["lines"] == 8 and info["applied"] is False
