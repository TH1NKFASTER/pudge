"""The lines decide where a map changes clocks, and which clock a stretch is on.

The windows put the change of clocks up to 80 s away from a 5 s longer pause in the middle of an
episode: up to 24 lines came out 5 s off. They left thirteen minutes a whole second off, where
three of 166 lines started with the video's own track, and kept a clock 47 s away for five lines.
The check for better subtitles did not see a preview of three or four lines 40 s off. Invented
timings only.
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from pudge import syncing
from pudge.subtitle_formats import parse_srt, write_srt
from pudge.subtitles import agreement, onset_lead, timeline_alignment, track_cuts
from pudge.subtitles.line_clocks import clock_of_its_lines, cuts_by_lines


def _dialogue(
    count: int, seed: int, *, pauses: dict[int, float] | None = None
) -> list[tuple[float, float, str]]:
    """Lines that follow each other, with a longer silence before the given ones."""
    rng = random.Random(seed)
    cues, time = [], 20.0
    for index in range(count):
        time += (pauses or {}).get(index, 0.0)
        length = rng.uniform(1.2, 3.6)
        cues.append((round(time, 3), round(time + length, 3), f"せりふ{index}"))
        time += length + rng.choice((0.1, 0.1, 0.3, 0.9, 1.8))
    return cues


def _track(cues, clocks: list[tuple[int, float]], seed: int, *, missing: float = 0.3) -> list[float]:
    """The video's own lines: each cue on the clock of its stretch (from line, offset), some of
    them worded as no line of their own, and lines only the track has."""
    rng = random.Random(seed)
    starts = []
    for index, (start, _end, _text) in enumerate(cues):
        offset = next(value for first, value in reversed(clocks) if index >= first)
        if rng.random() >= missing:
            starts.append(start + offset + rng.gauss(0.0, 0.06))
        if rng.random() < 0.15:
            starts.append(start + offset + rng.uniform(0.7, 2.5))
    return sorted(round(value, 3) for value in starts)


def _clock(offset: float, support: int = 10) -> dict[str, object]:
    return {"offset_seconds": offset, "support": support, "mean_score": 3.0, "mean_coverage": 0.9}


def _on(cues, boundary: float) -> int:
    return sum((start + end) / 2.0 < boundary for start, end, _text in cues)


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("jump", [5.0, -5.0, 31.0])
@pytest.mark.parametrize("wrong_by", [-9, 14])
def test_a_change_of_clocks_goes_where_the_lines_change(seed: int, jump: float, wrong_by: int) -> None:
    cues = _dialogue(120, seed, pauses={60: 12.0 if jump > 0 else 9.0})
    reference = _track(cues, [(0, -1.0), (60, -1.0 + jump)], seed + 100)
    found = cues[60 + wrong_by][0] - 0.05
    segments, boundaries, moves = cuts_by_lines(cues, reference, [_clock(-1.0), _clock(-1.0 + jump)], [found])
    assert _on(cues, boundaries[0]) == 60, (moves, boundaries)
    assert [row["offset_seconds"] for row in segments] == [-1.0, -1.0 + jump]
    assert len(moves) == 1 and moves[0]["lines"] == abs(wrong_by)
    assert moves[0]["old_source_time"] == round(found, 3)
    # There it stays.
    assert cuts_by_lines(cues, reference, segments, boundaries)[1:] == (boundaries, [])


def test_where_the_lines_leave_a_choice_the_silence_has_the_change() -> None:
    # Two lines before the pause have no counterpart in the track: either clock may have them.
    cues = _dialogue(80, 3, pauses={40: 15.0})
    reference = _track(cues, [(0, 0.0), (40, 5.0)], 4, missing=0.0)
    for index in (38, 39):
        reference = [value for value in reference if abs(value - cues[index][0]) > 1.4]
    _segments, boundaries, moves = cuts_by_lines(
        cues, reference, [_clock(0.0), _clock(5.0)], [cues[34][0] - 0.05]
    )
    assert cues[39][1] < boundaries[0] < cues[40][0], moves


def test_lines_on_a_third_clock_move_nothing() -> None:
    cues = _dialogue(90, 8, pauses={30: 10.0, 60: 10.0})
    reference = _track(cues, [(0, 0.0), (30, -48.0), (60, 5.0)], 9)
    found = cues[45][0] - 0.05
    _segments, boundaries, moves = cuts_by_lines(cues, reference, [_clock(0.0), _clock(5.0)], [found])
    assert moves == [] and boundaries == [found]


def test_clocks_less_than_a_second_apart_keep_their_change() -> None:
    cues = _dialogue(80, 5, pauses={40: 9.0})
    reference = _track(cues, [(0, 0.0), (40, 0.6)], 6)
    found = cues[30][0] - 0.05
    assert cuts_by_lines(cues, reference, [_clock(0.0), _clock(0.6)], [found])[1:] == ([found], [])


@pytest.mark.parametrize("lines_there", [5, 14])
def test_there_and_back_again_needs_lines_that_show_it(lines_there: int) -> None:
    pauses = {40: 60.0, 40 + lines_there: 60.0}
    cues = _dialogue(100, 21, pauses=pauses)
    real = lines_there == 14
    clocks = [(0, -1.0), (40, 13.0 if real else -1.0), (40 + lines_there, -1.02)]
    reference = _track(cues, clocks, 22, missing=0.1 if real else 0.3)
    if not real:  # three names called out, which the track has no lines for, meet it by chance
        for index in (40, 41, 44):
            reference = [value for value in reference if abs(value - cues[index][0] + 1.0) > 0.4]
            reference.append(cues[index][0] + 13.05)
        reference.sort()
    cuts = [cues[40][0] - 30.0, cues[40 + lines_there][0] - 30.0]
    segments, boundaries, moves = cuts_by_lines(
        cues, reference, [_clock(-1.0, 4), _clock(13.0, 1), _clock(-1.02, 9)], cuts
    )
    if real:
        assert (boundaries, moves) == (cuts, [])
        return
    # One clock again: the one measured on more lines.
    assert boundaries == [] and [row["offset_seconds"] for row in segments] == [-1.02]
    assert moves[0]["dropped_offset_seconds"] == [13.0] and moves[0]["lines"] == lines_there


def test_two_chance_clocks_in_a_row_go_together() -> None:
    cues = _dialogue(100, 23)
    reference = _track(cues, [(0, -42.2)], 24)
    clocks = [_clock(-42.2), _clock(-41.0, 2), _clock(-40.0, 1), _clock(-42.1, 9)]
    cuts = [cues[index][0] - 0.05 for index in (30, 37, 46)]
    segments, boundaries, moves = cuts_by_lines(cues, reference, clocks, cuts)
    assert boundaries == [] and [row["offset_seconds"] for row in segments] == [-42.1]
    assert moves[0]["dropped_offset_seconds"] == [-41.0, -40.0]


def test_a_cut_that_turns_two_lines_around_moves_on_by_a_line() -> None:
    # Two lines that follow each other, on clocks 6 s apart: the map would be refused.
    cues = _dialogue(80, 25, pauses={42: 7.5})
    reference = _track(cues, [(0, -4.0)], 26, missing=1.0) + [0.0]
    segments, boundaries, moves = cuts_by_lines(
        cues, sorted(reference), [_clock(-4.0), _clock(-10.0)], [cues[41][0] - 0.05]
    )
    assert _on(cues, boundaries[0]) == 42 and moves[0]["lines"] == 1
    assert [row["offset_seconds"] for row in segments] == [-4.0, -10.0]


def test_a_last_clock_whose_lines_are_all_on_the_one_before_is_gone() -> None:
    # Kingdom E31: the three lines of the preview, 7 s early on a clock of one window.
    cues = _dialogue(60, 13, pauses={57: 95.0})
    reference = _track(cues, [(0, 4.1)], 14, missing=0.0)
    segments, boundaries, moves = cuts_by_lines(
        cues, reference, [_clock(4.1), _clock(-3.25, 1)], [cues[57][0] - 40.0]
    )
    assert boundaries == [] and [row["offset_seconds"] for row in segments] == [4.1]
    assert moves[0]["lines"] == 3


def test_a_clock_is_read_off_its_lines() -> None:
    cues = _dialogue(60, 31)
    lines = [(start, end) for start, end, _text in cues]
    starts = _track(cues, [(0, -1.0)], 32)
    ends = sorted(end - 1.0 + random.Random(33).gauss(0.0, 0.1) for _start, end, _text in cues)
    found = clock_of_its_lines(lines, starts, ends, 0.0)
    assert found is not None and abs(float(found["offset_seconds"]) + 1.0) <= 0.06, found
    assert found["hits_before"] <= 0.5 * found["hits"]
    # On its clock already, too few lines, or a track with nothing of the file: no other clock.
    assert clock_of_its_lines(lines, starts, ends, -1.0) is None
    assert clock_of_its_lines(lines[:9], starts, ends, 0.0) is None
    other = _track(_dialogue(60, 77), [(0, 0.37)], 78)
    assert clock_of_its_lines(lines, other, None, 0.0) is None


def test_the_clock_of_half_the_lines_is_not_taken_for_all_of_them() -> None:
    # The change between the two is still to be found; until then neither half gives its clock up.
    cues = _dialogue(100, 35)
    lines = [(start, end) for start, end, _text in cues]
    starts = _track(cues, [(0, -0.4), (50, 1.3)], 36, missing=0.1)
    assert clock_of_its_lines(lines, starts, None, 0.0) is None
    found = clock_of_its_lines(lines[50:], starts, None, 0.0)
    assert found is not None and abs(float(found["offset_seconds"]) - 1.3) <= 0.06


def test_a_track_that_only_starts_its_lines_early_does_not_move_the_clock_so_far() -> None:
    # Every line of the track 0.6 s earlier than the file's, its ends 0.2 s: the ends decide.
    cues = _dialogue(80, 41)
    lines = [(start, end) for start, end, _text in cues]
    starts = _track(cues, [(0, -0.6)], 42)
    ends = sorted(end - 0.2 for _start, end, _text in cues)
    found = clock_of_its_lines(lines, starts, ends, 0.0)
    assert found is not None and abs(float(found["by_starts_seconds"]) + 0.6) <= 0.06
    assert abs(float(found["offset_seconds"]) + 0.2) <= 0.08, found


# --- the check for better subtitles ----------------------------------------------------------


def _file_and_track(preview: float) -> tuple[list, list, list]:
    """An episode with a preview of four lines after its ending, ``preview`` s off in one file."""
    cues = _dialogue(90, 51, pauses={86: 100.0})
    words = "春夏秋冬朝昼夕夜東西南北上下左右前後内外山川空海花鳥風月"
    rng = random.Random(52)
    cues = [(start, end, "".join(rng.sample(words, 9))) for start, end, _text in cues]
    moved = [(s + preview, e + preview, t) if i >= 86 else (s, e, t) for i, (s, e, t) in enumerate(cues)]
    track = [(start + rng.uniform(-0.08, 0.08), end, "line") for start, end, _text in cues]
    return cues, moved, track


def test_a_preview_of_a_few_lines_far_off_is_enough() -> None:
    right, early, track = _file_and_track(-40.0)
    found = agreement.compare(early, right, track)
    assert found["verdict"] == "better" and found["lines"] == 4, found
    assert agreement.compare(right, early, track)["verdict"] == "worse"
    # Two lines are not, nor lines the track does not have.
    two = [*early[:86], *right[86:88], *early[88:]]
    assert agreement.compare(two, right, track)["verdict"] == "same"
    assert agreement.compare(early, right, track[:86])["verdict"] == "same"


def test_three_lines_a_newer_version_puts_right_are_enough_in_the_same_file() -> None:
    right, _early, track = _file_and_track(0.0)
    late = [(s + 5.0, e + 5.0, t) if 40 <= i < 43 else (s, e, t) for i, (s, e, t) in enumerate(right)]
    # The track has two of the three.
    track = [cue for index, cue in enumerate(track) if index != 41]
    found = agreement.compare(late, right, track)
    assert found["verdict"] == "better" and 0.5 <= float(str(found["evidence"])) < 1.0, found
    # Of another file (here with one more line) that is not enough, and nothing is worse for it.
    other = [*right, (right[-1][1] + 5.0, right[-1][1] + 7.0, "別のファイルの台詞")]
    assert agreement.compare(late, other, track)["verdict"] == "same"
    assert agreement.compare(right, late, track)["verdict"] == "same"


# ------------------------------------------------------------------ the map of a finished file
def _finished(cues, clocks: list[tuple[int, float]]) -> list[tuple[float, float, str]]:
    offsets = [
        next(value for first, value in reversed(clocks) if index >= first) for index in range(len(cues))
    ]
    return [(start + shift, end + shift, text) for (start, end, text), shift in zip(cues, offsets)]


def _pairs(cues, output) -> list[tuple[int, int, float]]:
    return [(index, index, output[index][0] - cues[index][0]) for index in range(len(cues))]


@pytest.mark.parametrize("wrong_by", [-7, 6])
def test_a_speech_map_changes_clocks_where_the_track_does(wrong_by: int) -> None:
    cues = _dialogue(160, 51, pauses={80: 9.0})
    right = _finished(cues, [(0, -0.8), (80, 4.7)])
    track = _track(cues, [(0, -0.7), (80, 4.8)], 52)
    output = _finished(cues, [(0, -0.8), (80 + wrong_by, 4.7)])
    moved, info = track_cuts.correct_cuts(output, cues, _pairs(cues, output), track)
    assert info["applied"] is True and info["moved_cues"] == abs(wrong_by), info
    assert [round(cue[0], 3) for cue in moved] == [round(cue[0], 3) for cue in right]
    assert [cue[2] for cue in moved] == [cue[2] for cue in cues]
    # There it stays.
    again, info = track_cuts.correct_cuts(moved, cues, _pairs(cues, moved), track)
    assert again == moved and info["reason"] == "cuts_where_the_lines_change"


def test_a_line_without_a_twin_goes_with_the_lines_around_it() -> None:
    cues = _dialogue(160, 51, pauses={80: 9.0})
    track = _track(cues, [(0, -0.8), (80, 4.7)], 52)
    output = _finished(cues, [(0, -0.8), (72, 4.7)])
    pairs = [pair for pair in _pairs(cues, output) if pair[0] != 76]
    moved, info = track_cuts.correct_cuts(output, cues, pairs, track)
    assert info["applied"] is True and info["moved_cues"] == 8
    assert moved[76][0] == pytest.approx(cues[76][0] - 0.8)


def test_the_clocks_of_a_finished_file_are_not_doubted() -> None:
    # One line on a clock of its own and a stretch of five: other steps put them there.
    cues = _dialogue(160, 53, pauses={80: 9.0, 85: 6.0})
    output = _finished(cues, [(0, -0.8), (30, 0.9), (31, -0.8), (80, 3.1), (85, -0.8)])
    track = _track(cues, [(0, -0.8)], 54)
    moved, info = track_cuts.correct_cuts(output, cues, _pairs(cues, output), track)
    assert moved[30] == output[30]
    assert info["applied"] is False or info["moved_cues"] == 5


def test_a_file_beside_the_track_is_left_alone() -> None:
    cues = _dialogue(160, 55, pauses={80: 9.0})
    output = _finished(cues, [(0, -0.8), (72, 4.7)])
    rng = random.Random(56)
    sparse = sorted(rng.uniform(20.0, 600.0) for _ in range(60))
    assert (
        track_cuts.correct_cuts(output, cues, _pairs(cues, output), sparse)[1]["reason"] == "not_on_the_track"
    )
    assert (
        track_cuts.correct_cuts(output, cues, _pairs(cues, output), [])[1]["reason"] == "no_reference_track"
    )
    one = _finished(cues, [(0, -0.8)])
    assert track_cuts.correct_cuts(one, cues, _pairs(cues, one), sparse)[1]["reason"] == "one_clock"


@pytest.mark.parametrize(
    ("engine", "reason"),
    [("japanese-stt+alass", None), ("embedded-reference+timeline", "cut_by_the_timeline")],
)
def test_the_finished_file_is_cut_in_the_pipeline(
    engine: str, reason: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cues = _dialogue(160, 57, pauses={80: 9.0})
    track = _track(cues, [(0, -0.8), (80, 4.7)], 58)
    source, output = tmp_path / "source.srt", tmp_path / "output.srt"
    write_srt(cues, source, preserve_order=True)
    write_srt(_finished(cues, [(0, -0.8), (73, 4.7)]), output, preserve_order=True)
    monkeypatch.setattr(syncing, "_audio_speech_activity", lambda *args, **kwargs: [0.0, 1.0] * 50)
    monkeypatch.setattr(onset_lead, "speech_onsets", lambda activity: [])
    monkeypatch.setattr(syncing, "_cold_open_reference_starts", lambda *args, **kwargs: track)
    result: dict[str, object] = {"engine": engine}
    path = syncing._correct_clock_blocks(
        tmp_path / "video.mkv", source, output, result, tmp_path / "cache", syncing.SyncConfig()
    )
    check = result["cut_correction"]
    assert isinstance(check, dict)
    if reason:
        assert path == output and check["reason"] == reason
        return
    assert check["applied"] is True and check["moved_cues"] == 7
    assert result["output"] == str(path) and path != output
    assert parse_srt(path)[75][0] == pytest.approx(cues[75][0] - 0.8, abs=0.002)


# ------------------------------------------------------------------- more than a thousand lines
def test_a_thousand_lines_on_another_clock_do_not_overflow() -> None:
    cues = _dialogue(1400, 59)
    track = _track(cues, [(0, -0.9)], 60)
    found = clock_of_its_lines([(start, end) for start, end, _text in cues], track, None, 0.0)
    assert found is not None and abs(float(found["offset_seconds"]) + 0.9) <= 0.05


def test_a_thousand_song_syllables_in_one_window_do_not_overflow() -> None:
    cues = [(100.0 + 0.1 * index, 100.3 + 0.1 * index, f"か{index}") for index in range(1300)]
    track = [cue[0] + 400.0 for index, cue in enumerate(cues) if index // 20 % 3 != 2]
    windows = [
        (
            165.0,
            [
                timeline_alignment._WindowMatch(
                    center=165.0,
                    offset=400.0,
                    score=3.0,
                    matched=20,
                    source_count=20,
                    reference_count=20,
                    onset_coverage=1.0,
                    onset_f1=1.0,
                    activity_f1=1.0,
                    mean_error=0.1,
                    gap_fingerprint=0.9,
                    edge_hint_distance=None,
                )
            ],
        )
    ]
    runs = timeline_alignment._short_clock_runs(
        [start for start, _end, _text in cues], track, [0.0] * len(cues), windows
    )
    # So close to each other they start with a line of the track on any clock: no clock is shown.
    assert runs == []
