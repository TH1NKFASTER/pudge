"""What the lines themselves say about the clocks a timeline map gave them.

The windows of ``timeline_alignment`` find the clocks of a file against the video's own track
and lay a path through them. They see a clock on a grid of 0.25 to 1 s, and the change between
two clocks within about a minute (a 16 s window holds three or four lines). Once the clocks are
known a line tells more by itself: on its own clock it starts with a line of the track, on
another one it starts beside them.

``clock_of_its_lines``: the clock within 1.5 s of a found one that clearly more lines start on.
``cuts_by_lines``: each change of clocks between the two lines that change clocks.

Speech bench, December 2026 (6746 candidate files of 1629 episodes, each against its track): of
the lines these two moved 1075 got within 0.5 s of the speech and 76 left it, 59 of them in one
episode whose English track starts its lines 0.4 s early. 139 files whose map was refused came
out right, 4 right ones are refused.
"""

from __future__ import annotations

import bisect
import itertools
import math
import statistics

from ..alignment_guard import music_only

Line = tuple[float, float]  # start, end
Cue = tuple[float, float, str]
Segment = dict[str, object]

SONG_MARKS = ("\u266a", "\u266b", "\u266c")  # ♪ ♫ ♬


def is_song_text(text: str) -> bool:
    return any(mark in str(text or "") for mark in SONG_MARKS)


def music_mark_only(text: str) -> bool:
    """A music mark with no words (``♪～``, ``♬～``): no line to time against."""
    return music_only(text) and is_song_text(text)


def nearest_distance(values: list[float], target: float) -> float:
    count = len(values)
    if not count:
        return 999.0
    index = bisect.bisect_left(values, target)
    if index >= count:
        return abs(values[index - 1] - target)
    after = abs(values[index] - target)
    if index:
        before = abs(values[index - 1] - target)
        if before < after:
            return before
    return after


def nearest_residuals(lines: list[float], targets: list[float], shift: float, limit: float) -> list[float]:
    """For each line time moved by ``shift``: distance to the nearest target within ``limit``."""
    deltas: list[float] = []
    if not targets:
        return deltas
    for value in lines:
        moved = value + shift
        position = bisect.bisect_left(targets, moved)
        delta = min(
            (targets[i] - moved for i in (position - 1, position) if 0 <= i < len(targets)),
            key=abs,
        )
        if abs(delta) <= limit:
            deltas.append(delta)
    return deltas


def line_fits(
    onsets: list[float], reference_onsets: list[float], offset: float, tolerance: float
) -> list[float]:
    """How precisely each line starts on a reference line at ``offset``: 1 exact, 0 at ``tolerance``.

    A wrong clock in a dense scene still lands near some line, but rarely as close as the
    right clock does.
    """
    return [
        max(0.0, 1.0 - nearest_distance(reference_onsets, onset + offset) / tolerance) for onset in onsets
    ]


# A line starts "on" a reference line within this distance.
HIT_SECONDS = 0.3


def hit_counts(onsets: list[float], clocks: list[float], reference_onsets: list[float]) -> list[int]:
    """For each of ``clocks``: how many ``onsets`` it puts within ``HIT_SECONDS`` of a reference
    start (every pair at once; the short-clock search tries the 41 clocks of every proposal)."""
    import numpy as np

    reference: np.ndarray = np.asarray(reference_onsets, dtype=np.float64)
    targets = np.asarray(onsets, dtype=np.float64)[:, None] + np.asarray(clocks, dtype=np.float64)[None, :]
    position = np.searchsorted(reference, targets, side="left")
    size = int(reference.size)
    after = np.abs(reference[np.minimum(position, size - 1)] - targets) <= HIT_SECONDS
    before = np.abs(reference[np.maximum(position - 1, 0)] - targets) <= HIT_SECONDS
    hits = ((position < size) & after) | ((position > 0) & before)
    return [int(value) for value in hits.sum(axis=0)]


def binomial_tail(size: int, hits: int, rate: float) -> float:
    """The chance of ``hits`` or more out of ``size`` at ``rate`` each."""
    rate = min(0.95, max(1e-6, rate))
    try:
        return sum(math.comb(size, k) * rate**k * (1.0 - rate) ** (size - k) for k in range(hits, size + 1))
    except OverflowError:
        # A stretch of more than ~1000 lines (a film on one clock a second off): math.comb()
        # no longer fits a float, and the error cost the file its whole timeline, or its
        # clock-block, stretch and cold-open corrections. The same sum in logarithms.
        log_rate, log_rest, log_size = math.log(rate), math.log1p(-rate), math.lgamma(size + 1)
        return sum(
            math.exp(
                log_size
                - math.lgamma(k + 1)
                - math.lgamma(size - k + 1)
                + k * log_rate
                + (size - k) * log_rest
            )
            for k in range(hits, size + 1)
        )


# ---------------------------------------------------------------- the clock of a stretch of lines
CLOCK_REACH_SECONDS = 1.5
CLOCK_STEP_SECONDS = 0.05
CLOCK_MIN_LINES = 10
CLOCK_MIN_SHARE = 0.4
CLOCK_MIN_GAIN = 6
CLOCK_MIN_GAIN_SHARE = 0.2
CLOCK_MAX_CHANCE = 0.001
# Clocks beside the found one: how many lines start on a reference line there by chance.
CONTROL_OFFSETS = (-10.0, -7.0, -5.0, -4.0, -3.0, -2.0, 2.0, 3.0, 4.0, 5.0, 7.0, 10.0)
END_LIMIT_SECONDS = 0.5
END_DISAGREEMENT_SECONDS = 0.1


def clock_of_its_lines(
    lines: list[Line], reference_onsets: list[float], reference_ends: list[float] | None, offset: float
) -> dict[str, object] | None:
    """The clock within 1.5 s of ``offset`` that clearly more of these lines start on, or None.

    On its right clock at least 0.4 of a file's lines start within 0.3 s of a reference line, on
    any other about 0.2 (measured here on clocks 2-10 s away). Kingdom E03's first thirteen
    minutes at 0.0 s had 3 of 166 lines there, at -1.0 s 110; Yojouhan Shinwa Taikei E04's
    opening 3 of 49 at -5.0 s, 26 at -5.6 s.

    A track that shows every line early looks like another clock too (Isekai Suicide Squad E07:
    its starts 0.6 s before a right file's, its ends 0.2 s): the clock moves no further than the
    line ends agree.
    """
    count = len(lines)
    if count < CLOCK_MIN_LINES or not reference_onsets:
        return None
    onsets = [start for start, _end in lines]
    steps = round(CLOCK_REACH_SECONDS / CLOCK_STEP_SECONDS)
    clocks = [offset + step * CLOCK_STEP_SECONDS for step in range(-steps, steps + 1)]
    counts = hit_counts(onsets, clocks, reference_onsets)
    now, best = counts[steps], max(counts)
    chance = statistics.median(
        hit_counts(onsets, [offset + delta for delta in CONTROL_OFFSETS], reference_onsets)
    )
    if (
        best < CLOCK_MIN_SHARE * count
        or now > 0.6 * best
        or best - max(now, chance) < max(CLOCK_MIN_GAIN, CLOCK_MIN_GAIN_SHARE * count)
    ):
        return None
    if binomial_tail(count, best, max(0.05, chance / count)) * len(clocks) > CLOCK_MAX_CHANCE:
        return None
    # The middle of the clocks with (nearly) the most lines, then where those lines put it.
    top = [clock for clock, value in zip(clocks, counts) if value >= 0.95 * best]
    middle = statistics.median(top)
    clock = min(top, key=lambda value: (abs(value - middle), value))
    # The clock of one half of the lines is not the clock of them all.
    halves = (onsets[: count // 2], onsets[count // 2 :])
    if any(
        hit_counts(half, [clock], reference_onsets)[0] < 0.5 * best * len(half) / count for half in halves
    ):
        return None
    clock += float(statistics.median(nearest_residuals(onsets, reference_onsets, clock, HIT_SECONDS)))
    by_starts = clock
    if reference_ends:
        ends = nearest_residuals([end for _start, end in lines], reference_ends, clock, END_LIMIT_SECONDS)
        back = float(statistics.median(ends)) if len(ends) >= CLOCK_MIN_LINES else 0.0
        if back * (offset - clock) > 0.0 and abs(back) >= END_DISAGREEMENT_SECONDS:
            clock += math.copysign(min(abs(back), abs(offset - clock)), back)
    return {
        "offset_seconds": round(clock, 2),
        "by_starts_seconds": round(by_starts, 2),
        "lines": count,
        "hits": best,
        "hits_before": now,
        "hits_control": chance,
    }


# ------------------------------------------------------------------- the changes between clocks
FIT_SECONDS = 0.6
REACH_SECONDS = 216.0
# A change of clocks is worth a line's vote more in a silence this long than between two lines
# that follow each other.
SILENCE_SECONDS = 8.0
# Two clocks nearer than this cost a misplaced line less than a second, and a line fits both.
MIN_JUMP_SECONDS = 1.0
MIN_GAIN = 1.0
# More lines than this are moved only for more, and when the new clock explains them, not when
# neither does. (Bench: at a gain of 1.0 to 1.5 the line ends, which have no part in this, spoke
# for the move of 19 such lines and against that of 25; from 1.5 on for 4700 and against 270.)
FEW_LINES = 3
MANY_MIN_GAIN = 1.5
MIN_FIT_SHARE = 0.3
# A clock loses all its lines only for this much, one between two stretches of the same other
# clock (there and back again, two changes) when its lines do not show it by that much.
EMPTY_MIN_GAIN = 2.0
SAME_CLOCK_SECONDS = 0.5
EXCURSION_MIN_GAIN = 4.0
EXCURSION_CLOCKS = 3
ORDER_SECONDS = 0.25
OVERLAP_SECONDS = 0.3
PASSES = 3


def cuts_by_lines(
    cues: list[Cue],
    reference_onsets: list[float],
    segments: list[Segment],
    boundaries: list[float],
    *,
    min_gain: float = MIN_GAIN,
    only_cuts: bool = False,
) -> tuple[list[Segment], list[float], list[dict[str, object]]]:
    """(segments, boundaries, what was moved): each change of clocks where most lines keep theirs.

    Kingdom (Netflix files, a release with a 5 s longer pause in the middle of every episode):
    in 13 of 38 episodes the windows put the change up to 80 s away from that pause, inside a
    dialogue with 0.1 s between its lines, and up to 24 lines came out 5 s off.

    ``only_cuts``: the map of a finished file (``track_cuts``). Its clocks have been checked by
    their own steps, a clock of one line too; only the changes between them move.
    """
    cuts = _Cuts(cues, reference_onsets, segments, boundaries, min_gain=min_gain, may_reorder=only_cuts)
    if boundaries and len(cuts.lines) >= 2:
        if not only_cuts:
            cuts.drop_excursions()
        for _pass in range(PASSES):
            if not cuts.move():
                break
        if cuts.moves:
            cuts.drop_empty_clocks()
    return cuts.segments, cuts.boundaries, cuts.moves


def _offset(segment: Segment) -> float:
    return float(segment["offset_seconds"])  # type: ignore[arg-type]


class _Cuts:
    """A map's clocks over the lines of a file. A cut is an index: the first line on its right."""

    def __init__(
        self,
        cues: list[Cue],
        reference_onsets: list[float],
        segments: list[Segment],
        boundaries: list[float],
        *,
        min_gain: float = MIN_GAIN,
        may_reorder: bool = False,
    ) -> None:
        # Sung lines count half: the track may have none of the song.
        rows = sorted(
            (float(start), float(end), 0.5 if is_song_text(text) else 1.0)
            for start, end, text in cues
            if not music_mark_only(text)
        )
        self.lines: list[Line] = [(start, end) for start, end, _weight in rows]
        self.weights = [weight for _start, _end, weight in rows]
        self.reference_onsets = reference_onsets
        self.segments = [dict(segment) for segment in segments]
        self.boundaries = [float(value) for value in boundaries]
        self.moves: list[dict[str, object]] = []
        self.min_gain = min_gain
        # Whether a map that turns the order of two lines round is taken all the same.
        self.may_reorder = may_reorder
        # A line maps by its middle: a cut leaves every middle on its side.
        middles = [(start + end) / 2.0 for start, end in self.lines]
        self.middles_before = list(itertools.accumulate(middles, max))
        self.middles_after = list(itertools.accumulate(reversed(middles), min))[::-1]
        self.ends_before = list(itertools.accumulate((end for _start, end in self.lines), max))
        self.weight_sums = [0.0, *itertools.accumulate(self.weights)]
        self._fit_sums: dict[tuple[float, float], list[float]] = {}

    def index_of(self, boundary: float) -> int:
        return bisect.bisect_left(self.middles_before, boundary)

    def fit_sums(self, offset: float, tolerance: float = FIT_SECONDS) -> list[float]:
        """Sums over the lines of how exactly each starts with a reference line on this clock."""
        key = (offset, tolerance)
        if key not in self._fit_sums:
            fits = line_fits([start for start, _end in self.lines], self.reference_onsets, offset, tolerance)
            weighted = (fit * weight for fit, weight in zip(fits, self.weights))
            self._fit_sums[key] = [0.0, *itertools.accumulate(weighted)]
        return self._fit_sums[key]

    def silence(self, index: int) -> float:
        """0 to 1: how long nobody speaks before this line."""
        if not 0 < index < len(self.lines):
            return 1.0
        return min(1.0, max(0.0, self.lines[index][0] - self.ends_before[index - 1]) / SILENCE_SECONDS)

    def in_order(self, index: int, left: float, right: float) -> bool:
        """Whether the first line on the right of this cut still follows the last on its left."""
        if not 0 < index < len(self.lines):
            return True
        return self.lines[index][0] + right + ORDER_SECONDS >= self.lines[index - 1][0] + left

    def is_place(self, index: int, left: float, right: float) -> bool:
        """Whether a cut can go there: lines in order, and none running into another."""
        if not 0 < index < len(self.lines):
            return True
        return (
            self.middles_before[index - 1] < self.middles_after[index]
            and self.in_order(index, left, right)
            and self.lines[index][0] + right >= self.ends_before[index - 1] + left - OVERLAP_SECONDS
        )

    def boundary_at(self, index: int) -> float:
        if index <= 0:
            return self.lines[0][0] - 1.0
        if index >= len(self.lines):
            return self.ends_before[-1] + 1.0
        end, start = self.ends_before[index - 1], self.lines[index][0]
        if start <= end:
            end, start = self.middles_before[index - 1], self.middles_after[index]
        return (end + start) / 2.0

    def drop_excursions(self) -> None:
        """A clock (or a few) between two stretches of one other clock needs lines that show it.

        Kingdom E11: +46 s for five lines around the opening's silence, one of them exactly on
        the clock before and after it.
        """
        while any(
            self.drop_excursion(number, number + size)
            for size in range(1, EXCURSION_CLOCKS + 1)
            for number in range(1, len(self.segments) - size)
        ):
            pass

    def drop_excursion(self, number: int, following: int) -> bool:
        """Drop the clocks ``number`` up to ``following`` when their lines do not show them."""
        earlier, later = _offset(self.segments[number - 1]), _offset(self.segments[following])
        if abs(earlier - later) > SAME_CLOCK_SECONDS:
            return False
        cuts = [self.index_of(boundary) for boundary in self.boundaries[number - 1 : following]]
        first, last = cuts[0], cuts[-1]

        def fit(offset: float, start: int, end: int) -> float:
            sums = self.fit_sums(offset)
            return sums[end] - sums[start]

        own = sum(
            fit(_offset(segment), start, end)
            for segment, (start, end) in zip(self.segments[number:following], itertools.pairwise(cuts))
        )
        around = (fit(earlier, first, last) + fit(later, first, last)) / 2.0
        if own - around >= EXCURSION_MIN_GAIN * (following - number):
            return False
        self.moves.append(
            {
                "dropped_offset_seconds": [round(_offset(row), 3) for row in self.segments[number:following]],
                "old_source_time": round(self.boundaries[number - 1], 3),
                "until_source_time": round(self.boundaries[following - 1], 3),
                "lines": last - first,
                "gain": round(around - own, 2),
            }
        )
        # The clock measured on more lines is the one of the whole stretch.
        opens = self.index_of(self.boundaries[number - 2]) if number > 1 else 0
        closes = (
            self.index_of(self.boundaries[following]) if following < len(self.boundaries) else len(self.lines)
        )
        wider = self.segments[following if closes - last > first - opens else number - 1]
        self.segments[number - 1 : following + 1] = [wider]
        del self.boundaries[number - 1 : following]
        return True

    def move(self) -> bool:
        """One pass over the cuts, each between its neighbours. Whether one was moved."""
        moved = False
        for number, cut in enumerate(self.boundaries):
            left, right = _offset(self.segments[number]), _offset(self.segments[number + 1])
            if abs(right - left) < MIN_JUMP_SECONDS:
                continue
            low = self.boundaries[number - 1] if number else float("-inf")
            high = self.boundaries[number + 1] if number + 1 < len(self.boundaries) else float("inf")
            found = self.best_cut(cut, low, high, left, right)
            if found is None:
                continue
            index, row = found
            self.boundaries[number] = min(high, max(low, self.boundary_at(index)))
            row["new_source_time"] = round(self.boundaries[number], 3)
            self.moves.append(row)
            moved = True
        return moved

    def best_cut(
        self, cut: float, low: float, high: float, left: float, right: float
    ) -> tuple[int, dict[str, object]] | None:
        """The better place of this cut, or None when it stays where it is."""
        # No line counts for two clocks a second apart.
        tolerance = min(FIT_SECONDS, abs(right - left) / 2.0)
        left_sums, right_sums = self.fit_sums(left, tolerance), self.fit_sums(right, tolerance)
        opens, closes = self.index_of(low), self.index_of(high)
        first = max(opens, self.index_of(cut - REACH_SECONDS))
        last = min(closes, self.index_of(cut + REACH_SECONDS))
        here = self.index_of(cut)

        def worth(index: int) -> float:
            return (
                (left_sums[index] - left_sums[first])
                + (right_sums[last] - right_sums[index])
                + self.silence(index)
            )

        places = [
            index for index in range(first, last + 1) if index != here and self.is_place(index, left, right)
        ]
        if not places:
            return None

        def rank(index: int) -> tuple[float, int]:
            return round(worth(index), 9), -abs(index - here)

        best = max(places, key=rank)
        gain = worth(best) - worth(here)
        needed = self.min_gain
        if abs(best - here) > FEW_LINES:
            needed = max(needed, MANY_MIN_GAIN)
        if best in {opens, closes}:
            needed = max(needed, EMPTY_MIN_GAIN)
        if gain < needed:
            # Where it turns the order of two lines the whole map is refused: a few lines on or
            # back it does not.
            near = [index for index in places if abs(index - here) <= FEW_LINES]
            if self.may_reorder or self.in_order(here, left, right) or not near:
                return None
            best = max(near, key=rank)
            gain = worth(best) - worth(here)
        start, end = sorted((here, best))
        new_sums, old_sums = (left_sums, right_sums) if best > here else (right_sums, left_sums)
        fit = new_sums[end] - new_sums[start]
        # Lines neither clock explains are on a third one: they say nothing about this cut.
        if end - start > FEW_LINES and fit < MIN_FIT_SHARE * (
            self.weight_sums[end] - self.weight_sums[start]
        ):
            return None
        return best, {
            "old_source_time": round(cut, 3),
            "left_offset_seconds": round(left, 3),
            "right_offset_seconds": round(right, 3),
            "lines": end - start,
            "fit": round(fit, 2),
            "fit_before": round(old_sums[end] - old_sums[start], 2),
            "gain": round(gain, 2),
        }

    def drop_empty_clocks(self) -> None:
        """A clock no line is on any more is gone (a false clock of the last lines)."""
        number = 0
        while number < len(self.segments) and len(self.segments) > 1:
            start = self.boundaries[number - 1] if number else float("-inf")
            end = self.boundaries[number] if number < len(self.boundaries) else float("inf")
            if self.index_of(start) < self.index_of(end):
                number += 1
                continue
            del self.segments[number]
            del self.boundaries[min(number, len(self.boundaries) - 1)]
