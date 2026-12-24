"""A light novel on the clock of its audiobook, by the silences of the narrator.

The speech-to-text says roughly when each phrase is spoken: it mishears words (nothing to hold
on to for a line or two), and its word times slide by half a second around a pause. The silences
themselves are exact. Every one of them is given to a punctuation mark, or to none (a breath
inside a clause), for the whole book at once: in order, near the time the transcript gives, with
as much speech between two pauses as the text between them needs."""

from __future__ import annotations

import bisect
import itertools
import math
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Any

import numpy as np

# Characters that make no sound of their own: a small vowel or ゃゅょ joins the kana before it.
_SMALL = frozenset("ぁぃぅぇぉゃゅょゎァィゥェォャュョヮ")
_END, _LEAD, _DOTS, _COMMA, _BRACKET = 5, 4, 3, 2, 1  # the likelier a stop, the higher
_MARKS = {
    **dict.fromkeys("\r\n。！？!?", _END),
    **dict.fromkeys("、，,；;：:", _COMMA),
    **dict.fromkeys("「」『』（）()【】―—─", _BRACKET),
}
_IGNORED = {"Pc", "Pd", "Pe", "Pf", "Pi", "Po", "Ps", "Zl", "Zp", "Zs"}
_LEAST_PAUSE = 0.12
_WINDOW_STATES = 160
_FRESH_START = 3.0
# Seconds: how far the transcript's word times are off by themselves, per second away from the
# nearest heard word, and per second by which the time there does not suit the text.
_UNSURE, _UNSURE_AWAY, _UNSURE_MISFIT = 0.30, 0.16, 0.35
_FARTHEST = 9.0
_PLACE = 1.6
# Speech between two pauses against what the text there needs: seconds, and a share of it.
_SLACK, _SLACK_SHARE = 0.22, 0.13
_LENGTH = 0.9
# The cost of a mark the narrator does not stop at.
_READ_THROUGH = {_END: 2.2, _LEAD: 0.10, _DOTS: 1.0, _COMMA: 0.35, _BRACKET: 0.10}

Mark = tuple[int, int]  # (offset in the normalized text, strength)
Point = tuple[float, float]  # (offset, seconds)


def pause_marks(value: str) -> list[Mark]:
    """Where a narrator may stop."""
    offset = 0
    strengths: dict[int, int] = {}
    before = ""
    for character in unicodedata.normalize("NFKC", str(value or "")).casefold():
        strength = _MARKS.get(character, _DOTS if character == before == "." else 0)
        before = character
        if not character.isspace() and unicodedata.category(character) not in _IGNORED:
            offset += 1  # a ruled dash is a symbol: the reader counts it as a character
        if strength and offset:
            strengths[offset] = max(strength, strengths.get(offset, 0))
    return sorted(strengths.items())


def spoken_weight(character: str) -> float:
    """About how many morae a character of the normalized text takes."""
    if character in _SMALL:
        return 0.15
    if "ぁ" <= character <= "ヺ" or character == "ー":
        return 1.0
    if "一" <= character <= "鿿" or "㐀" <= character <= "䶿" or character == "々":
        return 1.85
    if character.isdigit():
        return 1.9
    if character.isalpha():
        return 0.8
    return 0.0  # ★, ♪: printed, not read


class _Speech:
    """Time with the silences taken out."""

    def __init__(self, regions: Iterable[dict[str, Any]]) -> None:
        spans = [(float(row["start"]), float(row["end"])) for row in regions]
        self.starts = [start for start, _end in spans]
        self.ends = [end for _start, end in spans]
        self.before = [0.0]
        for start, end in spans:
            self.before.append(self.before[-1] + end - start)
        self.gaps = [
            (end, start)
            for end, start in zip([0.0, *self.ends], self.starts)
            if start - end >= _LEAST_PAUSE - 1e-6
        ]

    def at(self, time: float) -> float:
        index = bisect.bisect_right(self.starts, time) - 1
        if index < 0:
            return 0.0
        return self.before[index] + min(time, self.ends[index]) - self.starts[index]

    def time(self, spoken: float) -> float:
        """The moment by which this much has been said (the end of a phrase, not the next one)."""
        index = max(0, bisect.bisect_left(self.before, spoken) - 1)
        if index >= len(self.starts):
            return self.ends[-1] if self.ends else 0.0
        return min(self.ends[index], self.starts[index] + max(0.0, spoken - self.before[index]))


def _weights(text: str) -> np.ndarray:
    return np.concatenate(([0.0], np.cumsum([spoken_weight(character) for character in text])))


def _paces(along: np.ndarray, spoken: np.ndarray) -> np.ndarray:
    """Weight per second of speech around each heard word: the reader speeds up and slows down."""
    overall = max(2.0, float(along[-1] - along[0]) / max(1e-6, float(spoken[-1] - spoken[0])))
    low = np.searchsorted(along, along - 90.0)
    high = np.minimum(len(along) - 1, np.searchsorted(along, along + 90.0))
    # Mixed with the book's own pace: a short stretch alone says little.
    pace = (along[high] - along[low] + 40.0) / (np.maximum(0.0, spoken[high] - spoken[low]) + 40.0 / overall)
    return np.clip(pace, overall * 0.6, overall * 1.6)


def _unexplained(length: float) -> float:
    """The cost of a silence inside a clause."""
    return min(5.0, 0.15 + 4.5 * max(0.0, length - _LEAST_PAUSE))


def _explained(length: float, strength: int) -> float:
    """The cost of a silence of this length at this mark."""
    if strength >= _DOTS:
        return max(0.0, 0.40 - length) * 4.0
    return 0.25 + (0.35 if strength == _BRACKET else 0.0) + min(2.5, 1.6 * max(0.0, length - 0.9))


def _stops(marks: Sequence[Mark], weights: np.ndarray) -> list[Mark]:
    """The marks with something said between them."""
    stops: list[Mark] = []
    for offset, strength in marks:
        if stops and weights[offset] == weights[stops[-1][0]]:
            # After a line of ★★★ the text goes on behind it, a line that opens with a dash
            # begins at the dash.
            if strength < stops[-1][1]:
                continue
            stops.pop()
        stops.append((offset, strength))
    return stops


def fit_pauses(
    heard: Sequence[Point], weights: np.ndarray, marks: Sequence[Mark], speech: _Speech
) -> list[tuple[float, float, int]]:
    """``(silence start, silence end, text offset)`` of every pause that a mark explains.
    ``heard``: the characters the transcript has, ``(offset, seconds)`` in order; ``weights``: how
    much is said before each character of the text."""
    marks = _stops([mark for mark in marks if 0 < mark[0] < len(weights) - 1], weights)
    if len(heard) < 2 or not marks or not speech.gaps:
        return []
    offsets = np.array([int(offset) for offset, _time in heard])
    along = weights[offsets]
    spoken = np.maximum.accumulate(np.array([speech.at(time) for _offset, time in heard]))
    paces = _paces(along, spoken)

    # When each mark is reached, in spoken seconds, and how sure that is: between the words heard
    # around it, or as far from the first or last one as the text takes to read.
    where = np.array([offset for offset, _strength in marks])
    places = weights[where]
    right = np.clip(np.searchsorted(offsets, where), 1, len(offsets) - 1)
    left = right - 1
    span = np.maximum(1e-6, along[right] - along[left])
    seconds = spoken[right] - spoken[left]
    pace = (paces[left] + paces[right]) / 2.0
    needed = span / pace
    share = (places - along[left]) / span
    away = np.clip(np.minimum(share, 1.0 - share), 0.0, 1.0) * np.maximum(seconds, needed)
    expected = spoken[left] + np.clip(share, 0.0, 1.0) * seconds
    outside = (
        np.where(share < 0.0, places - along[left], np.where(share > 1.0, places - along[right], 0.0)) / pace
    )
    expected += outside
    misfit = np.minimum(np.abs(seconds - needed), 6.0) * np.minimum(1.0, away)
    unsure = _UNSURE + _UNSURE_AWAY * (away + np.abs(outside)) + _UNSURE_MISFIT * misfit
    reach = np.minimum(_FARTHEST, 0.9 + 3.0 * unsure)

    gap_of: list[int] = []
    mark_of: list[int] = []
    costs: list[float] = []
    came_from: list[int] = []
    best_cost, best_state = 0.0, -1  # the cheapest so far: a fresh start after a lost stretch
    window = 0
    before_marks, before_costs, before_spoken = np.empty(0, int), np.empty(0), np.empty(0)
    silent = np.array([speech.at(end) for _start, end in speech.gaps])
    lows = np.searchsorted(expected, silent - _FARTHEST)
    highs = np.searchsorted(expected, silent + _FARTHEST, side="right")
    for gap_index, (start, end) in enumerate(speech.gaps):
        here, length = silent[gap_index], end - start
        near = np.arange(lows[gap_index], highs[gap_index])
        near = near[np.abs(expected[near] - here) <= reach[near]]
        found: list[tuple[int, float, int]] = []
        for mark in near.tolist():
            off = (expected[mark] - here) / unsure[mark]
            strength = marks[mark][1]
            own = _PLACE * math.log1p(off * off / _PLACE) + _explained(length, strength)
            own -= _unexplained(length) + _READ_THROUGH[strength]
            cost, source = (best_cost + _FRESH_START, best_state) if best_state >= 0 else (0.0, -1)
            if best_state >= 0 and mark_of[best_state] >= mark:
                cost, source = _FRESH_START, -1
            usable = np.flatnonzero(before_marks < mark)
            if len(usable):
                spent = here - before_spoken[usable]
                need = (places[mark] - places[before_marks[usable]]) / pace[mark]
                step = _LENGTH * np.log1p(
                    ((spent - need) / (_SLACK + _SLACK_SHARE * np.maximum(spent, need))) ** 2
                )
                step[spent < 0.3 * need - 0.1] += 6.0
                totals = before_costs[usable] + step
                pick = int(np.argmin(totals))
                if totals[pick] < cost:
                    cost, source = float(totals[pick]), window + int(usable[pick])
            found.append((mark, cost + own, source))
        if not found:
            continue
        for mark, cost, source in found:
            gap_of.append(gap_index)
            mark_of.append(mark)
            costs.append(cost)
            came_from.append(source)
            if cost < best_cost or best_state < 0:
                best_cost, best_state = cost, len(costs) - 1
        window = max(0, len(costs) - _WINDOW_STATES)
        before_marks = np.array(mark_of[window:])
        before_costs = np.array(costs[window:])
        before_spoken = silent[gap_of[window:]]
    if not costs:
        return []
    state = int(np.argmin(costs))
    fitted: list[tuple[float, float, int]] = []
    while state >= 0:
        start, end = speech.gaps[gap_of[state]]
        fitted.append((start, end, marks[mark_of[state]][0]))
        state = came_from[state]
    fitted.reverse()
    return fitted


def hold_at_pauses(heard: Iterable[Point], pauses: Sequence[tuple[float, float, int]]) -> list[Point]:
    """The clock with the text held at each pause's mark for as long as the narrator is silent;
    a word heard on the wrong side of a pause is left out."""
    starts = [start for start, _end, _offset in pauses]
    between: dict[int, list[Point]] = {}
    for offset, time in heard:
        index = bisect.bisect_right(starts, time) - 1  # the pause before this time
        if index >= 0 and time < pauses[index][1] and offset <= pauses[index][2]:
            index -= 1  # inside the silence, but of the words before it
        if index >= 0:
            if offset <= pauses[index][2]:
                continue
            time = max(time, pauses[index][1])
        if index + 1 < len(pauses):
            if offset >= pauses[index + 1][2]:
                continue
            time = min(time, pauses[index + 1][0])
        between.setdefault(index, []).append((float(offset), time))
    out: list[Point] = []
    for index in range(-1, len(pauses)):
        if index >= 0:
            start, end, offset = pauses[index]
            out += [(offset - 0.001, start), (offset - 0.001, max(start, end - 0.001)), (float(offset), end)]
        for point in between.get(index, []):
            if not out or (point[0] > out[-1][0] and point[1] > out[-1][1] + 1e-6):
                out.append(point)
    return out


def _read_between(needs: Sequence[float], spare: float) -> tuple[int, ...]:
    """Which of the chapters without a heard word fill ``spare`` seconds of speech best. (Of a page
    longer than a title the transcript has some word when it is read.)"""
    fits = [index for index, need in enumerate(needs) if need <= min(5.0, spare * 1.3 + 1.0)][:8]
    choices = itertools.chain.from_iterable(
        itertools.combinations(fits, count) for count in range(len(fits) + 1)
    )
    best = min(choices, key=lambda chosen: (abs(spare - sum(needs[index] for index in chosen)), len(chosen)))
    return best if abs(spare - sum(needs[index] for index in best)) < abs(spare) - 0.4 else ()


def book_clock(
    chapters: Sequence[dict[str, Any]], regions: Iterable[dict[str, Any]], duration: float
) -> list[dict[str, Any] | None]:
    """The clock of every chapter, ``{"start", "end", "anchors", "pauses"}``; None for one the
    audio does not read. ``chapters``: ``text`` (normalized), ``marks``, ``heard`` and ``title``
    (one that the text itself does not begin with, or empty), in order.

    The book is one text: a chapter begins at the end of the pause before its first word, and a
    title page of a few characters that the transcript did not get has its place between the
    chapters around it when there is speech for it. What is said between two chapters and is not
    in the text ("第三幕", an announcement) is one more word there, as long as the time left."""
    speech = _Speech(regions)
    known = [index for index, chapter in enumerate(chapters) if len(chapter["heard"]) >= 2]
    out: list[dict[str, Any] | None] = [None] * len(chapters)
    if not known or len(speech.starts) < 2:
        return out
    weights = [_weights(chapter["text"]) for chapter in chapters]
    heads = {k: weights[k][int(chapters[k]["heard"][0][0])] for k in known}
    tails = {k: weights[k][-1] - weights[k][int(chapters[k]["heard"][-1][0])] for k in known}
    begun = {k: speech.at(chapters[k]["heard"][0][1]) for k in known}
    ended = {k: speech.at(chapters[k]["heard"][-1][1]) for k in known}
    said = sum(weights[k][-1] - heads[k] - tails[k] for k in known)
    pace = max(2.0, said / max(1.0, sum(ended[k] - begun[k] for k in known)))

    titles = [_weights(str(chapter.get("title") or ""))[-1] / pace for chapter in chapters]

    # The chapters that are read, and the seconds of other speech before each.
    others: dict[int, float] = {}
    room = begun[known[0]] - heads[known[0]] / pace
    for index in reversed(range(known[0])):
        # Before the first heard chapter: as many as the audio has time for.
        if room < weights[index][-1] / pace - 0.5:
            break
        room -= weights[index][-1] / pace
        others[index] = 0.0
    others[known[0]] = 0.0
    others[min(others)] = max(0.0, room)
    for left, right in zip(known, known[1:]):
        needed = (tails[left] + heads[right]) / pace
        spare = begun[right] - ended[left] - needed
        quiet = range(left + 1, right)
        needs = [weights[index][-1] / pace for index in quiet]
        for chosen in _read_between(needs, spare):
            others[quiet[chosen]] = 0.0
            spare -= needs[chosen]
            needed += needs[chosen]
        # A title that is not in the text needs less proof than something unknown.
        others[right] = (
            spare if spare > (0.4 * titles[right] if titles[right] else 1.2 + 0.25 * needed) else 0.0
        )
    read = sorted(others)
    called = [others[index] > 0.0 for index in read[1:] if titles[index]]
    opening = titles[read[0]] if 2 * sum(called) > len(called) else 0.0

    along = [0.0]
    marks: list[Mark] = []
    heard: list[Point] = []
    leads, bases = [], []
    for index in read:
        if index == read[0]:
            along.append(along[-1] + max(0.0, others[index] - opening) * pace)
            others[index] = opening
        leads.append(len(along) - 1)
        marks.append((len(along) - 1, _LEAD if others[index] else _END))
        if others[index]:
            along.append(along[-1] + others[index] * pace)
            marks.append((len(along) - 1, _END))
        base = len(along) - 1
        bases.append(base)
        marks += [(base + offset, strength) for offset, strength in chapters[index]["marks"]]
        for offset, time in chapters[index]["heard"]:
            if not heard or (base + offset > heard[-1][0] and time > heard[-1][1]):
                heard.append((base + offset, time))
        along += (along[-1] + weights[index][1:]).tolist()
    close = len(along) - 1
    marks.append((close, _END))
    along.append(
        along[-1] + max(0.0, speech.before[-1] - ended[known[-1]] - tails[known[-1]] / pace) * pace + 0.1
    )
    strongest: dict[int, int] = {}
    for offset, strength in marks:
        strongest[offset] = max(strength, strongest.get(offset, 0))
    spread = np.array(along)
    pauses = fit_pauses(heard, spread, sorted(strongest.items()), speech)
    points = hold_at_pauses(heard, pauses)
    offsets = [point[0] for point in points]
    stopped = {offset: end for _start, end, offset in pauses}

    def moment(offset: int) -> float:
        """When this character begins."""
        if offset in stopped:
            return stopped[offset]
        index = bisect.bisect_left(offsets, offset)
        if index < len(points) and offsets[index] == offset:
            return points[index][1]
        if 0 < index < len(points):
            (before, since), (after, until) = points[index - 1], points[index]
            span = spread[int(after)] - spread[math.ceil(before)]
            share = (spread[offset] - spread[math.ceil(before)]) / span if span > 0 else 0.0
            return speech.time(speech.at(since) + share * (speech.at(until) - speech.at(since)))
        nearest, time = points[0] if index == 0 else points[-1]
        return speech.time(max(0.0, speech.at(time) + (spread[offset] - spread[math.ceil(nearest)]) / pace))

    # A chapter begins with what is said before its text, when that has a pause of its own.
    begins = [moment(base) for base in bases]
    starts = [min(stopped.get(lead, begin), begin) for lead, begin in zip(leads, begins)]
    finish = next((start for start, _end, offset in pauses if offset == close), moment(close))
    finish = min(float(duration), max(finish, starts[-1] + 0.05))
    counted = [offset for _start, _end, offset in pauses]
    for order, index in enumerate(read):
        base, length = bases[order], len(chapters[index]["text"])
        start = max(0.0, starts[order])
        end = starts[order + 1] if order + 1 < len(read) else finish
        if end <= start:
            continue
        inner = points[bisect.bisect_right(offsets, base) : bisect.bisect_left(offsets, base + length)]
        clock = [(0.0, start)]
        if start + 0.02 < begins[order] < end:
            clock.append((0.0, begins[order]))
        clock += [(offset - base, time) for offset, time in inner if clock[-1][1] < time < end]
        clock.append((float(length), end))
        out[index] = {
            "start": round(start, 3),
            "end": round(end, 3),
            "anchors": [
                {"offset": int(offset) if offset == int(offset) else round(offset, 4), "time": round(time, 3)}
                for offset, time in clock
            ],
            "pauses": bisect.bisect_right(counted, base + length) - bisect.bisect_right(counted, base),
        }
    return out
