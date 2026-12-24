"""The changes between the clocks of a finished file, put where its lines change clocks on the
video's own track.

A map made from the Japanese speech or by ALASS changes clocks where its own evidence does, a
few lines beside the right place: Kingdom E01 (a release with 5.5 s longer breaks) went over to
the next clock six lines early and to the one after it two lines late, each of them 5.5 s off.
The English track of that release says between which two lines the clocks change
(``line_clocks.cuts_by_lines``). A timeline was made on the track and has done this already.

Sync bench, December 2026 (1074 single files on other maps than a timeline's): 20 changes moved,
240 lines with them. The line ends of the track have no part in the choice; they speak for 217 of
these lines and against 11.
"""

from __future__ import annotations

import bisect
import itertools
import statistics
from collections.abc import Sequence
from typing import Any

from .clock_blocks import _in_order, _runs
from .line_clocks import FIT_SECONDS, cuts_by_lines, music_mark_only, nearest_residuals

VERSION = "track-cuts-1"
MIN_LINES = 40
# A file with fewer of its lines near a line of the track is on other clocks than the track's.
MIN_TRACK_SHARE = 0.5
MIN_GAIN = 2.0
ORDER_TOLERANCE_SECONDS = 0.25

Cue = tuple[float, float, str]


def correct_cuts(
    output: Sequence[Cue],
    source: Sequence[Cue],
    pairs: Sequence[tuple[int, int, float]],
    track_starts: Sequence[float],
) -> tuple[list[Cue], dict[str, object]]:
    """``output`` with the lines beside a misplaced change on their own side's clock.

    ``pairs`` are (source index, output index, output - source start) of the lines matched to
    the source, ``track_starts`` the line starts of the video's own track."""
    cues = [(float(start), float(end), text) for start, end, text in output]
    diagnostics: dict[str, object] = {"version": VERSION, "applied": False, "moves": []}
    chain = _in_order(pairs)
    runs: list[dict[str, Any]] = _runs(chain)
    track = sorted(float(value) for value in track_starts)
    if len(runs) < 2:
        return cues, {**diagnostics, "reason": "one_clock"}
    if len(chain) < MIN_LINES or not track:
        return cues, {**diagnostics, "reason": "too_few_lines" if track else "no_reference_track"}
    near = nearest_residuals([cues[index][0] for index, _shift in chain], track, 0.0, FIT_SECONDS)
    share = len(near) / len(chain)
    diagnostics["track_share"] = round(share, 3)
    if share < MIN_TRACK_SHARE:
        return cues, {**diagnostics, "reason": "not_on_the_track"}
    lead = statistics.median(near)
    source_of = {index: position for position, index, _shift in pairs}
    lines = [source[source_of[index]] for index, _shift in chain]
    middles = [(float(start) + float(end)) / 2.0 for start, end, _text in lines]
    sizes = list(itertools.accumulate(int(run["size"]) for run in runs))
    clocks = [float(run["shift"]) for run in runs]
    boundaries = [(middles[size - 1] + middles[size]) / 2.0 for size in sizes[:-1]]
    segments: list[dict[str, Any]]
    segments, cuts, moves = cuts_by_lines(
        lines,
        track,
        [{"offset_seconds": clock + lead} for clock in clocks],
        boundaries,
        min_gain=MIN_GAIN,
        only_cuts=True,
    )
    diagnostics["moves"] = moves
    if not moves:
        return cues, {**diagnostics, "reason": "cuts_where_the_lines_change"}
    deltas = [
        float(segments[bisect.bisect_right(cuts, middle)]["offset_seconds"])
        - lead
        - clocks[bisect.bisect_right(sizes, position)]
        for position, middle in enumerate(middles)
    ]
    moved = list(cues)
    count = 0
    for delta, group in itertools.groupby(range(len(chain)), key=lambda position: round(deltas[position], 3)):
        if not delta:
            continue
        positions = list(group)
        # A line between two moved ones that has no twin in the source goes with them.
        for index in range(chain[positions[0]][0], chain[positions[-1]][0] + 1):
            start, end, text = cues[index]
            new_start = max(0.0, start + delta)
            moved[index] = (new_start, max(new_start + 0.05, end + delta), text)
            count += 1
    if _turned_round(moved) > _turned_round(cues):
        return cues, {**diagnostics, "reason": "breaks_line_order"}
    return moved, {**diagnostics, "applied": True, "moved_cues": count}


def _turned_round(cues: Sequence[Cue]) -> int:
    starts = [start for start, _end, text in cues if not music_mark_only(text)]
    return sum(later + ORDER_TOLERANCE_SECONDS < earlier for earlier, later in itertools.pairwise(starts))
