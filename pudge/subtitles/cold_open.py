"""The block of lines before the opening song, on its own clock when speech and text both say so.

A TV capture can carry a cold open on another clock than the episode after its opening: in
The Fable (NTV) the lines before the opening came 5 s early in several episodes while the
rest was right, and a block of four to eight lines is below what every clock search (window
segments, text plateaus, clock blocks) will move. Here the dialogue lines before the first
run of music marks (the opening song) are tried at other clocks (``TEXT_SEARCH_SECONDS`` either
way). A clock is taken only when the Japanese transcript's text sits clearly better beside
the lines there (``MIN_TEXT_GAIN`` in the weighted text score) and more of their starts land
on speech onsets (``MIN_ONSET_GAIN`` more lines, at least half of them), and the lines stay
before the line after the block. Without a transcript nothing is tried: on a few lines the
onsets alone are not evidence.

The video's own non-Japanese track (its line starts, at the file's usual lead against it) is
the other witness: Kami wa Game ni Ueteiru. E3 and Bukiyou na Senpai. E8 (no transcript) had
their cold opens 9-10 s early, Yojouhan Shinwa Taikei E6 5 s early, and the English track's
lines agreed with the speech on the right clock. A clock is taken on that track when at least
half of the block's lines start on its lines (``MIN_REFERENCE_SHARE``), the two witnesses
together gain half the block over the current clock (``MIN_COMBINED_GAIN_SHARE``: reference
lines plus speech onsets, ``MIN_REFERENCE_GAIN`` and ``MIN_ONSET_GAIN`` each at least, onsets
on ``REFERENCE_MIN_ONSET_SHARE`` of the lines), and a transcript, when there is one, does not
read it worse. In dense dialogue few lines start after a pause, so the onsets alone do not
reach half the block there (Yojouhan Shinwa Taikei E6: 10 of 23 lines, the English track
16). The track's lead in a cold open can differ from the episode's by a quarter second
(Eiyuu-ou E5): its lines count at the clock or ``REFERENCE_NEAR_SECONDS`` either side.
A cold open can be long (32 lines before Yojouhan Shinwa Taikei E9's opening) and 10 s off.
The transcript is read within ``TEXT_SEARCH_SECONDS``: wider, a long block read better 8.75 s
off its right clock in The Fable E1. The reference track is read line by line, within
``REFERENCE_SEARCH_SECONDS``.

A TV file often marks no opening song: the opening is then the first long gap in the dialogue
(``OPENING_GAP_*``; 103 s in Kami wa Game ni Ueteiru. E3, 114 s in Bukiyou na Senpai. E8).
A music mark over the cold open's own music before its first line does not end it there
(Black Clover 2nd Season E10: "♬～" from 0:02, the opening a 92 s gap after the block).

Back on the source file's own clock (a TV cold open keeps its file times) the reference track
is enough at a smaller shift: it has to read the block clearly better than every clock near
the current one, not than every clock within ``REFERENCE_MIN_SHIFT_SECONDS`` (Black Clover 2nd
Season E10: 2.1 s late, its transcript over the music no text at all, 1.75 s earlier the
English track starts on 5 of the 9 lines instead of 1).

Lines a shift put before the file start were written at its 0.1 s minimum, all on one instant
(``CLAMPED_START_SECONDS``): they get their places back from the source file on the block's
clock (``source_times``) before the block is tried at another one, or the block stays. Lines the
file's own author lost that way (``_unstacked``: at 0 s and running into the next line) go back
to back before the next line, each as long as it is: Yojouhan Shinwa Taikei E6 has two of them
in a file re-timed for that very release (its CRC in the name), the cold open 5.2 s early.

A translation carries the spoken lines, not the gasps, laughs and cries between them
(``_vocalization``: words of at most two kana once their marks are gone, ``はっ…``,
``ハーッ…　ハーッ…``, ``ぐっ…``). The track's share is read on the spoken lines then, with the
onsets on half the block: FX Senshi Kurumi-chan E12 (AT-X lines on a Crunchyroll file that
opens on a 5 s notice card) had its cold open 5 s early, 7 of its 11 lines vocalizations;
the English track was on all 3 of the spoken lines 5 s later, the onsets on 9 of the 11.
"""

from __future__ import annotations

import bisect
import statistics
from collections.abc import Callable, Mapping, Sequence

from .timeline_alignment import _MAX_TIMING_CUE_SECONDS, _music_mark_only

VERSION = "cold-open-7"
MAX_BLOCK_START_SECONDS = 180.0
MIN_LINES = 3
MAX_LINES = 45
TEXT_SEARCH_SECONDS = 8.0
REFERENCE_SEARCH_SECONDS = 12.0
SEARCH_STEP_SECONDS = 0.25
MIN_SHIFT_SECONDS = 1.0
MIN_TEXT_GAIN = 0.1
MIN_ONSET_GAIN = 2
MIN_ONSET_SHARE = 0.5
ONSET_TOLERANCE_SECONDS = 0.3
MIN_REFERENCE_GAIN = 3
MIN_REFERENCE_SHARE = 0.5
MIN_COMBINED_GAIN_SHARE = 0.5
REFERENCE_MIN_ONSET_SHARE = 0.35
REFERENCE_TOLERANCE_SECONDS = 0.3
REFERENCE_NEAR_SECONDS = 0.25
# The track's evidence moves a block this far at least, and beats every clock nearer than
# that (a block of evenly spaced lines reads well a line's spacing off): a cold open on
# another clock is seconds off (5-10 s in every case seen).
REFERENCE_MIN_SHIFT_SECONDS = 2.0
# Near the block's own clock in the source file the transcript is read past
# TEXT_SEARCH_SECONDS: a TV file's cold open keeps its file times while the episode after the
# opening moved (Black Clover 2nd Season E8: 9.8 s, Kami wa Game ni Ueteiru. E3: 9 s).
SOURCE_CLOCK_WINDOW_SECONDS = 1.0
# There a transcript reading the block far better is enough with onsets on a third of its
# lines (a climax scored over, Black Clover 2nd Season E8: text 0.38 -> 0.83, onsets 2 of 5).
SOURCE_CLOCK_MIN_TEXT_GAIN = 0.3
SOURCE_CLOCK_MIN_ONSET_SHARE = 0.35
SOURCE_CLOCK_MIN_ONSET_GAIN = 1
# There the reference track is enough with onsets on SOURCE_CLOCK_REFERENCE_MIN_ONSET_SHARE of
# the lines, from MIN_SHIFT_SECONDS on, when it reads the block clearly better than every clock
# near the current one (Black Clover 2nd Season E10: the cold open 2.1 s late over its music,
# the transcript there no text at all; the English track 1 of 9 lines -> 5, onsets 0 -> 3).
SOURCE_CLOCK_REFERENCE_MIN_ONSET_SHARE = 0.3
# The file's lead against the reference track: lines outside the block with a reference line
# start this near, at least REFERENCE_MIN_LEAD_LINES of them.
REFERENCE_LEAD_WINDOW_SECONDS = 1.0
REFERENCE_MIN_LEAD_LINES = 20
# A transcript (when there is one) must not read the reference's clock worse than this.
TEXT_TOLERANCE = 0.02
ORDER_TOLERANCE_SECONDS = 0.25
# A moved line ends this long before the next dialogue line it would run into, and lasts at
# least END_MIN_SECONDS; a song mark it overlaps starts END_GAP_SECONDS after the block.
END_GAP_SECONDS = 0.1
END_MIN_SECONDS = 0.3
# An opening without music marks: a gap between two dialogue lines this long.
OPENING_GAP_MIN_SECONDS = 60.0
OPENING_GAP_MAX_SECONDS = 150.0
# ALASS writes a negative time as 0 s, write_srt as its 0.1 s minimum start.
CLAMPED_START_SECONDS = 0.1005

Cue = tuple[float, float, str]


# Marks around a vocalization: punctuation, the long vowel and small tsu, brackets, quotes.
_VOCAL_MARKS = frozenset("…‥。、，．,.！？!?～〜ー―－-・っッ()（）「」『』《》〈〉【】[]\"'“”")


def _kana(character: str) -> bool:
    return "\u3041" <= character <= "\u309f" or "\u30a0" <= character <= "\u30ff"


def _vocalization(text: str) -> bool:
    """A gasp, a laugh or a cry (``はっ…``, ``ハハッ　ハハッ…``, ``ぐっ…　ぐっ…``): every word at most
    two kana once its marks are gone. Translations leave these lines out."""
    words = [
        "".join(character for character in word if character not in _VOCAL_MARKS)
        for word in str(text).replace("\u3000", " ").split()
    ]
    words = [word for word in words if word]
    return bool(words) and all(len(word) <= 2 and all(_kana(c) for c in word) for word in words)


def _song_line(cue: Cue) -> bool:
    """A music mark, a cue over a whole song, or a short mark without a letter (``…``, ``♪♪``).

    A short spoken line (``え？``, ``はい``, ``うん``) is dialogue: counted as a song line it
    ended the block at the first interjection, so a cold open with one was never checked
    whole (too few lines before it, or only those lines moved)."""
    start, end, text = cue
    if _music_mark_only(text) or end - start > _MAX_TIMING_CUE_SECONDS:
        return True
    stripped = str(text).strip()
    return len(stripped) <= 2 and not any(character.isalnum() for character in stripped)


def head_block(cues: Sequence[Cue]) -> tuple[list[int], int | None]:
    """Indices of the dialogue lines before the first run of song lines, and the index of the
    first dialogue line after that run (``None`` when there is no such shape); without song
    lines, the lines before the first opening-long gap in the dialogue."""
    head, following = _head_before_song(cues)
    if head:
        return head, following
    return _head_before_gap(cues)


def _head_before_song(cues: Sequence[Cue]) -> tuple[list[int], int | None]:
    head: list[int] = []
    for index, cue in enumerate(cues):
        if cue[0] > MAX_BLOCK_START_SECONDS:
            return [], None
        if _song_line(cue):
            if not head:
                continue
            following = next((k for k in range(index, len(cues)) if not _song_line(cues[k])), None)
            return head, following
        head.append(index)
    return [], None


def _head_before_gap(cues: Sequence[Cue]) -> tuple[list[int], int | None]:
    """The dialogue before the first gap of an opening's length (music marks before its first
    line skipped); none when a song line comes after a line (the song shape decides there)."""
    head: list[int] = []
    head_end = 0.0
    for index, (start, end, text) in enumerate(cues):
        if _song_line((start, end, text)):
            if not head:
                # A mark over the cold open's own music before its first line (Black Clover
                # 2nd Season E10: "♬～" 0:02-0:12): the dialogue after it is still the block.
                continue
            return [], None
        if head and OPENING_GAP_MIN_SECONDS <= start - head_end <= OPENING_GAP_MAX_SECONDS:
            return head, index
        if start > MAX_BLOCK_START_SECONDS:
            return [], None
        head.append(index)
        head_end = max(head_end, end)
    return [], None


def _unstacked(block: Sequence[Cue], cut: Sequence[bool]) -> list[Cue]:
    """``block`` with the lines its file cut at 0 s (``cut``) back to back before the first line
    that was not cut, when they run into it (a line that ends before it was not cut)."""
    result = list(block)
    limit = next((start for (start, _end, _text), lost in zip(block, cut) if not lost), None)
    if limit is None:
        return result
    for position in reversed(range(len(block))):
        start, end, line = block[position]
        if not cut[position] or end <= limit:
            continue
        length = end - start
        limit -= END_GAP_SECONDS
        result[position] = (limit - length, limit, line)
        limit -= length
    return result


def _placed_block(
    cues: Sequence[Cue], head: Sequence[int], source_times: Mapping[int, tuple[float, float]] | None
) -> tuple[list[Cue] | None, int]:
    """The block's lines, with the ones clamped to the file start back on the block's clock
    (``None`` when a clamped line has no place to go back to), and how many were clamped."""
    clamped = [index for index in head if 0.0 <= cues[index][0] <= CLAMPED_START_SECONDS]
    if not clamped:
        return [cues[index] for index in head], 0
    times = source_times or {}
    deltas = [
        cues[index][0] - float(times[index][0]) for index in head if index not in clamped and index in times
    ]
    if not deltas or any(index not in times for index in clamped):
        return None, len(clamped)
    delta = statistics.median(deltas)
    block: list[Cue] = []
    cut: list[bool] = []
    for index in head:
        start, end, line = cues[index]
        lost = False
        if index in clamped:
            source_start, source_end = (float(value) for value in times[index])
            if source_start + delta < CLAMPED_START_SECONDS:  # else the map put it there itself
                start, end = source_start + delta, source_end + delta
                lost = source_start <= CLAMPED_START_SECONDS
        block.append((start, end, line))
        cut.append(lost)
    return _unstacked(block, cut), len(clamped)


def _source_shift(
    cues: Sequence[Cue], head: Sequence[int], source_times: Mapping[int, tuple[float, float]] | None
) -> float | None:
    """The shift that puts the block back on the source file's own clock (``None`` unknown)."""
    times = source_times or {}
    deltas = [
        float(times[index][0]) - cues[index][0]
        for index in head
        if index in times and not 0.0 <= cues[index][0] <= CLAMPED_START_SECONDS
    ]
    return statistics.median(deltas) if deltas else None


def _nearest(ordered: Sequence[float], value: float) -> float | None:
    position = bisect.bisect_left(ordered, value)
    near = [ordered[k] for k in (position - 1, position) if 0 <= k < len(ordered)]
    return min(near, key=lambda item: abs(item - value)) if near else None


def _reference_lead(cues: Sequence[Cue], skip: set[int], reference: Sequence[float]) -> float | None:
    """Median (nearest reference start - line start) over the lines outside the block."""
    leads = []
    for index, (start, _end, _text) in enumerate(cues):
        if index in skip:
            continue
        near = _nearest(reference, start)
        if near is not None and abs(near - start) <= REFERENCE_LEAD_WINDOW_SECONDS:
            leads.append(near - start)
    return statistics.median(leads) if len(leads) >= REFERENCE_MIN_LEAD_LINES else None


def check_cold_open(
    output: Sequence[Cue],
    onsets: Sequence[float],
    text_score: Callable[[list[Cue]], float | None] | None,
    reference_starts: Sequence[float] = (),
    source_times: Mapping[int, tuple[float, float]] | None = None,
) -> tuple[list[Cue], dict[str, object]]:
    """``output`` with its cold open moved (see above); ``text_score`` scores how well the
    transcript's text sits beside the given lines (``None`` when nothing is compared);
    ``reference_starts`` are the line starts of the video's non-Japanese track;
    ``source_times`` maps an output line's index to its times in the source file."""
    cues = [(float(start), float(end), text) for start, end, text in output]
    diagnostics: dict[str, object] = {"version": VERSION, "applied": False}
    reference = sorted(float(value) for value in reference_starts)
    if text_score is None and not reference:
        diagnostics["reason"] = "no_transcript"
        return cues, diagnostics
    head, following = head_block(cues)
    if not MIN_LINES <= len(head) <= MAX_LINES or following is None:
        diagnostics["reason"] = "no_cold_open"
        return cues, diagnostics
    reference_lead = _reference_lead(cues, set(head), reference) if reference else None
    if text_score is None and reference_lead is None:
        diagnostics["reason"] = "no_transcript"
        return cues, diagnostics
    ordered = sorted(float(value) for value in onsets)
    current = [cues[i] for i in head]
    block, clamped = _placed_block(cues, head, source_times)
    if block is None:
        diagnostics.update({"lines": len(head), "clamped_lines": clamped, "reason": "clamped_lines_unplaced"})
        return cues, diagnostics

    def hits(lines: Sequence[Cue], shift: float = 0.0) -> int:
        count = 0
        for start, _end, _text in lines:
            target = start + shift
            position = bisect.bisect_left(ordered, target)
            if any(
                0 <= k < len(ordered) and abs(ordered[k] - target) <= ONSET_TOLERANCE_SECONDS
                for k in (position - 1, position)
            ):
                count += 1
        return count

    def text(lines: Sequence[Cue], shift: float = 0.0) -> float:
        if text_score is None:
            return 0.0
        value = text_score([(start + shift, end + shift, line) for start, end, line in lines])
        return float(value) if value is not None else 0.0

    def reference_hits(lines: Sequence[Cue], shift: float = 0.0) -> int:
        if reference_lead is None:
            return 0
        count = 0
        for start, _end, _text in lines:
            target = start + shift + reference_lead
            near = _nearest(reference, target)
            if near is not None and abs(near - target) <= REFERENCE_TOLERANCE_SECONDS:
                count += 1
        return count

    # What the lines read now (clamped ones where they are), against the block moved whole.
    text_now, hits_now, reference_now = text(current), hits(current), reference_hits(current)
    lines = len(block)
    # The lines a translation carries: the track's share is read on them (see above).
    spoken = [cue for cue in block if not _vocalization(cue[2])]
    share_lines: list[Cue] = spoken if spoken and len(spoken) < lines else list(block)
    # Read on fewer lines, the onsets have to be on half the block (the gasps start on breath).
    share_onsets = MIN_ONSET_SHARE * lines if len(share_lines) < lines else 0.0

    def reference_near(shift: float, among: Sequence[Cue] | None = None) -> int:
        return max(
            reference_hits(block if among is None else among, shift + near)
            for near in (-REFERENCE_NEAR_SECONDS, 0.0, REFERENCE_NEAR_SECONDS)
        )

    # The best both witnesses read the block near where it is: a far clock has to beat it.
    local_steps = int(round(REFERENCE_MIN_SHIFT_SECONDS / SEARCH_STEP_SECONDS))
    best_here = (
        max(
            hits(block, step * SEARCH_STEP_SECONDS) + reference_near(step * SEARCH_STEP_SECONDS)
            for step in range(1 - local_steps, local_steps)
        )
        if reference_lead is not None
        else 0
    )
    limit = cues[following][0] + ORDER_TOLERANCE_SECONDS
    first_start = min(start for start, _end, _text in block)
    last_start = max(start for start, _end, _text in block)
    # The best both witnesses read the block near its current clock: the file's own clock has
    # to beat that (and only that: it is a clock the block had, not one a search found).
    current_steps = int(round(MIN_SHIFT_SECONDS / SEARCH_STEP_SECONDS))
    best_current = (
        max(
            hits(block, step * SEARCH_STEP_SECONDS) + reference_near(step * SEARCH_STEP_SECONDS)
            for step in range(1 - current_steps, current_steps)
        )
        if reference_lead is not None
        else 0
    )
    best: tuple[tuple[int, float, int, int, float], float, float, int, int, str] | None = None
    source_shift = _source_shift(cues, head, source_times)
    search = TEXT_SEARCH_SECONDS
    if reference_lead is not None:
        search = REFERENCE_SEARCH_SECONDS
    if source_shift is not None:
        search = max(search, min(REFERENCE_SEARCH_SECONDS, abs(source_shift) + SOURCE_CLOCK_WINDOW_SECONDS))
    steps = int(round(search / SEARCH_STEP_SECONDS))
    shifts = [step * SEARCH_STEP_SECONDS for step in range(-steps, steps + 1)]
    if source_shift is not None and abs(source_shift) <= search:
        # The file's own clock itself, not only the grid steps around it.
        shifts.append(round(source_shift, 3))
    for shift in shifts:
        if abs(shift) < MIN_SHIFT_SECONDS:
            continue
        if last_start + shift > limit or first_start + shift < 0.0:
            continue
        count = hits(block, shift)
        on_source_clock = (
            source_shift is not None and abs(shift - source_shift) <= SOURCE_CLOCK_WINDOW_SECONDS
        )
        if count - hits_now < (SOURCE_CLOCK_MIN_ONSET_GAIN if on_source_clock else MIN_ONSET_GAIN):
            continue
        value = text(block, shift)
        matched = reference_near(shift) if reference_lead is not None else 0
        shared = (
            matched
            if len(share_lines) == lines
            else (reference_near(shift, share_lines) if reference_lead is not None else 0)
        )
        share_ok = shared >= MIN_REFERENCE_SHARE * len(share_lines) and count >= share_onsets
        text_agrees = (
            text_score is not None
            and abs(shift) <= TEXT_SEARCH_SECONDS
            and count - hits_now >= MIN_ONSET_GAIN
            and count >= MIN_ONSET_SHARE * lines
            and value - text_now >= MIN_TEXT_GAIN
        ) or (
            text_score is not None
            and on_source_clock
            and count >= SOURCE_CLOCK_MIN_ONSET_SHARE * lines
            and value - text_now >= SOURCE_CLOCK_MIN_TEXT_GAIN
        )
        reference_agrees = (
            reference_lead is not None
            and count - hits_now >= MIN_ONSET_GAIN
            and abs(shift) >= REFERENCE_MIN_SHIFT_SECONDS
            and count >= REFERENCE_MIN_ONSET_SHARE * lines
            and matched - reference_now >= MIN_REFERENCE_GAIN
            and share_ok
            and (count - hits_now) + (matched - reference_now) >= MIN_COMBINED_GAIN_SHARE * lines
            and count + matched > best_here
            and (text_score is None or value >= text_now - TEXT_TOLERANCE)
        ) or (
            reference_lead is not None
            and on_source_clock
            and count - hits_now >= SOURCE_CLOCK_MIN_ONSET_GAIN
            and count >= SOURCE_CLOCK_REFERENCE_MIN_ONSET_SHARE * lines
            and matched - reference_now >= MIN_REFERENCE_GAIN
            and share_ok
            and (count - hits_now) + (matched - reference_now) >= MIN_COMBINED_GAIN_SHARE * lines
            and count + matched > best_current
            and (text_score is None or value >= text_now - TEXT_TOLERANCE)
        )
        if not (text_agrees or reference_agrees):
            continue
        evidence = "+".join(
            name for name, ok in (("text", text_agrees), ("reference", reference_agrees)) if ok
        )
        # Where the evidence reads the same, the clock nearest the file's own wins.
        nearness = -abs(shift - source_shift) if on_source_clock and source_shift is not None else -99.0
        key = (int(text_agrees) + int(reference_agrees), value, matched, count, nearness)
        if best is None or key > best[0]:
            best = (key, shift, value, count, matched, evidence)
    diagnostics.update(
        {
            "lines": len(block),
            "block_start_seconds": round(block[0][0], 3),
            "block_end_seconds": round(block[-1][0], 3),
            "text_score": round(text_now, 3) if text_score is not None else None,
            "onset_hits": hits_now,
            "clamped_lines": clamped,
            "source_shift_seconds": round(source_shift, 3) if source_shift is not None else None,
            "head_kind": "song" if any(_song_line(cue) for cue in cues[head[-1] + 1 : following]) else "gap",
            "reference_hits": reference_now if reference_lead is not None else None,
            "reference_lead_seconds": round(reference_lead, 3) if reference_lead is not None else None,
            "spoken_lines": len(spoken),
        }
    )
    if best is None:
        diagnostics["reason"] = "current_clock_kept"
        return cues, diagnostics
    _key, shift, value, count, matched, evidence = best
    moved = set(head)
    for index, (start, end, line) in zip(head, block):
        cues[index] = (start + shift, end + shift, line)
    marks_moved = 0
    # The music marks before the block's first line are its own music, on its clock: left
    # where they were, one moved earlier ran over the first lines (Black Clover 2nd Season E10:
    # "♬～" 0:04-0:14 over a line moved to 0:12).
    for index in range(head[0]):
        start, end, line = cues[index]
        if not _song_line(cues[index]):
            continue
        new_start = max(0.0, start + shift)
        cues[index] = (new_start, max(new_start + END_MIN_SECONDS, end + shift), line)
        marks_moved += 1
    if shift > 0.0:
        # Moved later, the block's lines may run into what follows. A dialogue line after
        # the block ends them (the move limit checked only the block's last start). The
        # song marks after the block are on the old clock like the block was (the opening
        # starts when the cold open ends): one the moved lines now overlap starts after
        # them instead of cutting a line short.
        for index in head:
            start, end, line = cues[index]
            later = [
                cues[k][0]
                for k in range(index + 1, len(cues))
                if k not in moved and not _song_line(cues[k]) and cues[k][0] > start
            ]
            if later:
                end = min(end, max(start + END_MIN_SECONDS, min(later) - END_GAP_SECONDS))
            cues[index] = (start, end, line)
        moved_start = min(cues[k][0] for k in head)
        block_end = max(cues[k][1] for k in head)
        for k in range(head[0] + 1, len(cues)):
            if k in moved or not _song_line(cues[k]):
                continue
            start, end, line = cues[k]
            if start < moved_start or start >= block_end:
                continue
            new_start = block_end + END_GAP_SECONDS
            if end - new_start >= END_MIN_SECONDS:
                cues[k] = (new_start, end, line)
                marks_moved += 1
    diagnostics.update(
        {
            "applied": True,
            "reason": "text_and_onsets_agree" if "text" in evidence else "reference_and_onsets_agree",
            "evidence": evidence,
            "moved_cues": [head[0], head[-1]],
            "shift_seconds": round(shift, 3),
            "text_score_moved": round(value, 3) if text_score is not None else None,
            "onset_hits_moved": count,
            "reference_hits_moved": matched if reference_lead is not None else None,
            "song_marks_moved": marks_moved,
        }
    )
    return cues, diagnostics
