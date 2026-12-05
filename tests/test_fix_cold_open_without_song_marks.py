"""A cold open before an opening without music marks, and lines clamped to the file start.

Bench (base-nov26): Kami wa Game ni Ueteiru. E3 (AT-X), Eiyuu-ou E5 and Bukiyou na Senpai.
E8 kept cold opens 9-10 s early. Their files mark no opening song: the opening is a gap of
103-114 s in the dialogue, so no block was found. The shift that put the cold open early also
put its first lines before the file start, all written at 0.1 s; moved as they were, they
would have stayed on one instant. They get their places back from the source file now.
A transcript is read within 8 s (wider, The Fable E1's block read better 8.75 s off its
right clock), and near the block's own clock in the source file: Black Clover 2nd Season E8's
five cold-open lines (three of them on 0.1 s) were 9.8 s early, the transcript read them
far better back on the file's clock, but a climax scored over gave speech onsets for two
of the five lines only. Invented data only.
"""

from __future__ import annotations

import random
from pathlib import Path

from pudge import syncing
from pudge.subtitle_formats import parse_srt, write_srt
from pudge.subtitles import cold_open

SHIFT = -9.0  # the clock of the episode after the opening, which the cold open was put on


def _true_starts(count: int = 12, seed: int = 5) -> list[float]:
    rng = random.Random(seed)
    starts, t = [], 2.0
    for _ in range(count):
        starts.append(round(t, 2))
        t += rng.uniform(2.2, 4.4)
    return starts


def _body(start: float = 160.0, count: int = 120, seed: int = 7) -> list[tuple[float, float, str]]:
    rng = random.Random(seed)
    cues, t = [], start
    for k in range(count):
        cues.append((round(t, 2), round(t + 2.0, 2), f"本編の台詞{k}"))
        t += rng.uniform(2.5, 5.0)
    return cues


def _clamped(start: float, end: float) -> tuple[float, float]:
    """write_srt's minimum start, the line keeping its length."""
    return (0.1, round(0.1 + end - start, 3)) if start < 0.1 else (start, end)


def _tv_episode():
    true = _true_starts()
    source_cold = [(t, t + 2.0, f"冒頭の台詞{i}") for i, t in enumerate(true)]
    body = _body()
    source = source_cold + [(s - SHIFT, e - SHIFT, text) for s, e, text in body]
    output = [(*_clamped(s + SHIFT, e + SHIFT), text) for s, e, text in source_cold] + body
    rng = random.Random(3)
    onsets = sorted(
        [t + 0.1 for t in true] + [c[0] + 0.1 for c in body] + [rng.uniform(0, 700) for _ in range(100)]
    )
    english = sorted([t + 0.2 for t in true] + [c[0] + 0.2 for c in body])
    return true, source, output, onsets, english


def _source_times(source, output):
    return {index: (source[index][0], source[index][1]) for index in range(len(output))}


def test_without_music_marks_the_opening_is_the_long_gap() -> None:
    _true, _source, output, _onsets, _english = _tv_episode()
    head, following = cold_open.head_block(output)
    assert head == list(range(12)) and following == 12
    # Song marks before the gap: the marks decide (here: a block before them, none after).
    marked = [*output[:3], (12.0, 40.0, "♪～"), *output[3:]]
    assert cold_open.head_block(marked) == ([0, 1, 2], 4)
    # No gap of an opening's length: no block.
    plain = [(2.0 + 4.0 * i, 4.0 + 4.0 * i, f"台詞{i}") for i in range(100)]
    assert cold_open.head_block(plain) == ([], None)


def test_the_cold_open_moves_with_its_clamped_lines_spread_again() -> None:
    true, source, output, onsets, english = _tv_episode()
    assert [c[0] for c in output[:2]] == [0.1, 0.1]  # on one instant
    moved, info = cold_open.check_cold_open(output, onsets, None, english, _source_times(source, output))
    assert info["applied"] is True and info["evidence"] == "reference"
    assert info["head_kind"] == "gap" and info["clamped_lines"] == 2
    assert info["shift_seconds"] == -SHIFT
    assert [round(c[0], 3) for c in moved[:12]] == true
    assert [round(c[1] - c[0], 3) for c in moved[:12]] == [2.0] * 12
    assert moved[12:] == output[12:]


def test_clamped_lines_without_a_place_keep_the_block() -> None:
    _true, _source, output, onsets, english = _tv_episode()
    moved, info = cold_open.check_cold_open(output, onsets, None, english)
    assert info["applied"] is False and info["reason"] == "clamped_lines_unplaced"
    assert moved == output


def test_a_transcript_is_read_within_eight_seconds() -> None:
    true = _true_starts()
    output = [(t - 8.75, t - 8.75 + 2.0, f"冒頭の台詞{i}") for i, t in enumerate(true)]
    output = [(s + 12.0, e + 12.0, text) for s, e, text in output] + _body()
    true = [t + 12.0 for t in true]
    rng = random.Random(3)
    onsets = sorted(
        [t + 0.1 for t in true]
        + [c[0] + 0.1 for c in output[12:]]
        + [rng.uniform(0, 700) for _ in range(100)]
    )

    def text_score(cues):
        return sum(1.0 if abs(c[0] - t) <= 1.0 else 0.3 for c, t in zip(cues, true)) / len(cues)

    _moved, info = cold_open.check_cold_open(output, onsets, text_score)
    assert info["applied"] is False and info["reason"] == "current_clock_kept"
    # The reference track still reads it there.
    english = sorted([t + 0.2 for t in true] + [c[0] + 0.2 for c in output[12:]])
    moved, info = cold_open.check_cold_open(output, onsets, text_score, english)
    assert info["applied"] is True and info["evidence"] == "reference" and info["shift_seconds"] == 8.75
    assert [round(c[0], 3) for c in moved[:12]] == [round(t, 3) for t in true]


def test_the_sync_step_gives_the_check_the_source_times(tmp_path: Path, monkeypatch) -> None:
    true, source_cues, output_cues, onsets, english = _tv_episode()
    source = tmp_path / "source.srt"
    output = tmp_path / "output.srt"
    reference = tmp_path / "reference.en.srt"
    write_srt(source_cues, source, preserve_order=True)
    write_srt([(s + SHIFT, e + SHIFT, t) for s, e, t in source_cues], output, preserve_order=True)
    assert [c[0] for c in parse_srt(output)[:2]] == [0.1, 0.1]
    write_srt([(t, t + 1.0, f"line {i}") for i, t in enumerate(english)], reference, preserve_order=True)
    activity = [0.0] * int(700 * 100)
    for onset in onsets:
        for k in range(int(round(onset * 100)), min(len(activity), int(round(onset * 100)) + 20)):
            activity[k] = 1.0
    monkeypatch.setattr(syncing, "_audio_speech_activity", lambda *args, **kwargs: activity)
    result: dict[str, object] = {
        "engine": "alass",
        "timing_reference": str(reference),
        "timing_reference_language": "eng",
    }
    path = syncing._correct_clock_blocks(
        tmp_path / "video.mkv", source, output, result, tmp_path / "cache", syncing.SyncConfig()
    )
    check = result["cold_open_check"]
    assert check["applied"] is True and check["clamped_lines"] == 2, check
    starts = [round(c[0], 2) for c in parse_srt(path)[:12]]
    assert all(abs(a - b) <= 0.3 for a, b in zip(starts, true)), (starts, true)


def test_a_short_cold_open_goes_back_to_its_file_clock_on_the_transcript() -> None:
    true = [2.07, 4.07, 8.07, 10.58, 20.39]
    source_cold = [(t, t + 2.0, f"冒頭の台詞{i}") for i, t in enumerate(true)]
    body = _body(start=144.46)
    source = source_cold + [(s + 9.76, e + 9.76, text) for s, e, text in body]
    output = [(*_clamped(s - 9.76, e - 9.76), text) for s, e, text in source_cold] + body
    assert [c[0] for c in output[:3]] == [0.1, 0.1, 0.1]
    rng = random.Random(3)
    # A climax over music: onsets for two of the five lines only.
    onsets = sorted([8.17, 20.49] + [c[0] + 0.1 for c in body] + [rng.uniform(30, 700) for _ in range(100)])

    def text_score(cues):
        return sum(1.0 if abs(c[0] - t) <= 1.0 else 0.2 for c, t in zip(cues, true)) / len(cues)

    moved, info = cold_open.check_cold_open(output, onsets, text_score, (), _source_times(source, output))
    assert info["applied"] is True and info["evidence"] == "text", info
    assert info["source_shift_seconds"] == 9.76 and abs(info["shift_seconds"] - 9.76) <= 0.5
    assert all(abs(c[0] - t) <= 0.5 for c, t in zip(moved[:5], true))
    # The same evidence far from the file's clock moves nothing (the transcript is read
    # within 8 s there).
    shifted = {index: (s + 30.0, e + 30.0) for index, (s, e) in _source_times(source, output).items()}
    _moved, info = cold_open.check_cold_open(output, onsets, text_score, (), shifted)
    assert info["applied"] is False
