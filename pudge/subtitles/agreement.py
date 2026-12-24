"""Which of two prepared subtitles of an episode has its lines on the video's clock.

A quality number tells how sure the run that made a file was, not where its lines are. Shouwa
Genroku S2 E8 (a TV file mapped in October) had its first five minutes 20 to 80 s late at 85
points, confidence A; every later check made a right one at 63 points, confidence C, and threw
it away.

The two files say mostly the same words, so a line of one is found in the other by its
beginning (``_pairs``). Where a stretch of such lines sits at another time in the two files
(``Limits.min_shift`` or more beyond the files' usual difference), one of them is on a wrong
clock there, and the video's own non-Japanese track says which. On its own clock a line starts
within 0.15 s of a line of the track 58 times out of 100 and ends so near one 52 times, on
another clock 8 times: each is evidence for the file that has it there (``_Witness``), and a
stretch of three lines can be enough (the preview after the ending of eight Kingdom episodes, 36
to 47 s early). Two right files split or worded in another way have no such stretch, however many
of their lines meet the track.
"""

from __future__ import annotations

import bisect
import re
import statistics
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

VERSION = "agreement-2"


@dataclass(frozen=True)
class Limits:
    # A pair's difference from the files' usual one that means another clock.
    min_shift: float
    # Such pairs in a row (a single contrary pair may sit between two of them) on one shift.
    min_run: int
    same_shift: float
    # Lines of all those stretches, and how near a line of the track they have to start.
    min_lines: int
    tolerance: float
    # Two maps of one file: no usual difference between them, one lead against the track.
    one_file: bool = False
    # A shorter run counts when its lines lie this far apart in the two files.
    short_run: int = 0
    short_run_shift: float = 2.0


# Two files of one episode: on one clock their lines differ by up to 0.3 s.
TWO_FILES = Limits(min_shift=0.5, min_run=5, same_shift=0.6, min_lines=3, tolerance=0.3, short_run=3)
# Two maps of one file: every line has its pair, so a smaller difference tells (Kingdom E38:
# the speech map 0.45 s off for ten minutes, the timeline on the track).
TWO_MAPS = Limits(min_shift=0.35, min_run=10, same_shift=0.35, min_lines=20, tolerance=0.25, one_file=True)
# The map with this much more of its lines on the track tells the file's lead against it.
CLEARER_SHARE = 0.1
LEAD_WINDOW_SECONDS = 1.0
MAX_LEAD_SECONDS = 0.35
MIN_SHARE = 0.55
MIN_SHARE_GAIN = 0.25
# Over many lines a track that is split in another way still tells (Shibou Yuugi de Meshi wo
# Kuu. E5: 112 lines 4.8 s apart, 0.49 of them on the track against 0.14).
MANY_LINES = 40
MANY_LINES_MIN_SHARE = 0.45
# Two files: what a line start or end says about its clock by its distance to the nearest one of
# the track (the logarithm of how much more often it is so near on the right clock than on a
# wrong one).
EXACT_SECONDS = 0.15
NEAR_SECONDS = 0.3
EXACT_EVIDENCE = 2.0
AWAY_EVIDENCE = -1.0
# How much more the lines of one file have to say than those of the other, by how far the
# stretch lies apart in the two. A few seconds off is what a chance clock looks like (the search
# for short clocks tries hundreds near the right one), under two what another start of the same
# line does. Speech bench, pairs of the files of 1629 episodes with one such stretch: at the
# evidence asked for here 1 verdict in 100 was against the speech; 2 to 6 s apart at half of it
# 1 in 4.
MIN_EVIDENCE = ((6.0, 6.0), (2.0, 18.0), (0.0, 24.0))
# Of the same lines at other times half of it is enough for the candidate: a newer version of the
# alignment moved them (between two versions, at half to all of this evidence, the speech was for
# the newer one in 15 files and for the older one in none).
SAME_LINES_EVIDENCE = 0.5
# A file or a track with fewer lines says nothing.
MIN_FILE_LINES = 60
# The beginning of a line that is compared, without marks, readings and speaker names.
MIN_KEY_LETTERS = 4
KEY_LETTERS = 8

Cue = tuple[float, float, str]
Pair = tuple[Cue, Cue]

_BRACKETED = re.compile(r"[(（\[［【〈《<].*?[)）\]］】〉》>]", re.S)


def _key(text: str) -> str:
    """The first letters of a line, without marks: the same in two files of the same words."""
    plain = _BRACKETED.sub("", unicodedata.normalize("NFKC", str(text)))
    letters = "".join(character for character in plain if character.isalnum())
    return letters[:KEY_LETTERS] if len(letters) >= MIN_KEY_LETTERS else ""


def _same_beginning(first: str, second: str) -> bool:
    size = min(len(first), len(second))
    return size >= MIN_KEY_LETTERS and first[:size] == second[:size]


def _pairs(previous: Sequence[Cue], candidate: Sequence[Cue]) -> list[Pair]:
    """(line of ``previous``, line of ``candidate``) that begin with the same words, in the order
    of both files (a repeated phrase is not matched across the episode)."""
    places: dict[str, list[int]] = {}
    keys = [_key(text) for _start, _end, text in candidate]
    for index, key in enumerate(keys):
        if key:
            places.setdefault(key[:MIN_KEY_LETTERS], []).append(index)
    # The longest run of pairs rising in both files (patience on the candidate's index).
    tails: list[int] = []
    nodes: list[tuple[int, int, int]] = []  # previous index, candidate index, earlier node
    ends: list[int] = []  # node ending the best run of each length
    for index, (_start, _end, text) in enumerate(previous):
        key = _key(text)
        if not key:
            continue
        options = [k for k in places.get(key[:MIN_KEY_LETTERS], ()) if _same_beginning(key, keys[k])]
        for option in reversed(options):
            length = bisect.bisect_left(tails, option)
            nodes.append((index, option, ends[length - 1] if length else -1))
            if length == len(tails):
                tails.append(option)
                ends.append(len(nodes) - 1)
            else:
                tails[length] = option
                ends[length] = len(nodes) - 1
    result: list[Pair] = []
    node = ends[-1] if ends else -1
    while node >= 0:
        first, second, node = nodes[node]
        result.append((previous[first], candidate[second]))
    result.reverse()
    return result


def _moved_stretches(pairs: Sequence[Pair], limits: Limits) -> list[list[Pair]]:
    """Runs of pairs further apart in time than the files usually are."""
    if not pairs:
        return []
    usual = statistics.median(b[0] - a[0] for a, b in pairs)
    if limits.one_file or abs(usual) >= limits.min_shift:
        usual = 0.0  # one of the files is on another clock from end to end
    runs: list[list[Pair]] = []
    current: list[Pair] = []
    shift = 0.0
    contrary = 0
    for pair in pairs:
        value = pair[1][0] - pair[0][0] - usual
        if abs(value) >= limits.min_shift and (not current or abs(value - shift) <= limits.same_shift):
            current.append(pair)
            shift = statistics.median(b[0] - a[0] - usual for a, b in current)
            contrary = 0
            continue
        if current and contrary < 1:
            contrary += 1
            continue
        runs.append(current)
        contrary = 0
        current = [pair] if abs(value) >= limits.min_shift else []
        shift = value
    runs.append(current)

    def counts(run: list[Pair]) -> bool:
        if len(run) >= limits.min_run:
            return True
        if not limits.short_run or len(run) < limits.short_run:
            return False
        return abs(statistics.median(b[0] - a[0] - usual for a, b in run)) >= limits.short_run_shift

    return [run for run in runs if run and counts(run)]


def _distance(ordered: Sequence[float], value: float) -> float:
    position = bisect.bisect_left(ordered, value)
    near = [ordered[k] - value for k in (position - 1, position) if 0 <= k < len(ordered)]
    return min(near, key=abs)


def _lead(times: Sequence[float], track: Sequence[float], limit: float = MAX_LEAD_SECONDS) -> float:
    """The file's usual lead against the track (of its line starts, or of its line ends)."""
    near = [
        value for value in (_distance(track, time) for time in times) if abs(value) <= LEAD_WINDOW_SECONDS
    ]
    lead = statistics.median(near) if near else 0.0
    return max(-limit, min(limit, lead))


def _share(starts: Sequence[float], lead: float, track: Sequence[float], tolerance: float) -> float:
    hits = sum(abs(_distance(track, start + lead)) <= tolerance for start in starts)
    return hits / len(starts)


class _Witness:
    """The video's own track, asked about the lines of one file."""

    def __init__(self, track: Sequence[Cue], file: Sequence[Cue]) -> None:
        self.starts = sorted({round(float(cue[0]), 3) for cue in track})
        self.ends = sorted({round(float(cue[1]), 3) for cue in track})
        self.start_lead = _lead([cue[0] for cue in file], self.starts)
        self.end_lead = _lead([cue[1] for cue in file], self.ends, LEAD_WINDOW_SECONDS)

    def evidence(self, lines: Sequence[Cue]) -> float:
        """How much these lines say that the file is on the track's clock there."""
        distances = [abs(_distance(self.starts, cue[0] + self.start_lead)) for cue in lines]
        distances += [abs(_distance(self.ends, cue[1] + self.end_lead)) for cue in lines]
        return sum(
            EXACT_EVIDENCE if value <= EXACT_SECONDS else 0.0 if value <= NEAR_SECONDS else AWAY_EVIDENCE
            for value in distances
        )


def compare(
    previous: Sequence[Cue],
    candidate: Sequence[Cue],
    reference: Sequence[Cue],
    limits: Limits = TWO_FILES,
) -> dict[str, object]:
    """``{"verdict": "better" | "worse" | "same" | "unknown", ...}`` for ``candidate``.

    ``reference``: the lines of the video's own non-Japanese track."""
    old = sorted(cue for cue in previous if cue[1] > cue[0])
    new = sorted(cue for cue in candidate if cue[1] > cue[0])
    lines = [cue for cue in reference if float(cue[1]) > float(cue[0])]
    track = sorted({round(float(cue[0]), 3) for cue in lines})
    result: dict[str, object] = {"version": VERSION, "verdict": "unknown"}
    if min(len(old), len(new), len(track)) < MIN_FILE_LINES:
        result["reason"] = "too_few_lines"
        return result
    pairs = _pairs(old, new)
    result["pairs"] = len(pairs)
    if len(pairs) < MIN_FILE_LINES // 2:
        result["reason"] = "other_words"
        return result
    stretches = _moved_stretches(pairs, limits)
    rows: list[dict[str, object]] = [
        {
            "lines": len(run),
            "previous_seconds": [round(run[0][0][0], 1), round(run[-1][0][0], 1)],
            "shift_seconds": round(statistics.median(b[0] - a[0] for a, b in run), 2),
        }
        for run in stretches
    ]
    result.update(verdict="same", stretches=rows)
    moved = [pair for run in stretches for pair in run]
    if len(moved) < limits.min_lines:
        return result
    old_starts, new_starts = [cue[0] for cue in old], [cue[0] for cue in new]
    old_lead, new_lead = _lead(old_starts, track), _lead(new_starts, track)
    if limits.one_file:
        # Half of its lines on another clock are its usual lead then: the clearer map's holds.
        clearer = _share(old_starts, old_lead, track, limits.tolerance) - _share(
            new_starts, new_lead, track, limits.tolerance
        )
        if clearer >= CLEARER_SHARE:
            new_lead = old_lead
        elif clearer <= -CLEARER_SHARE:
            old_lead = new_lead
    old_share = _share([a[0] for a, _b in moved], old_lead, track, limits.tolerance)
    new_share = _share([b[0] for _a, b in moved], new_lead, track, limits.tolerance)
    result.update(
        {"lines": len(moved), "previous_share": round(old_share, 3), "candidate_share": round(new_share, 3)}
    )
    if not limits.one_file:
        by_old, by_new = _Witness(lines, old), _Witness(lines, new)
        weight = 0.0
        for run, row in zip(stretches, rows):
            evidence = by_new.evidence([b for _a, b in run]) - by_old.evidence([a for a, _b in run])
            row["evidence"] = evidence
            shift = abs(statistics.median(b[0] - a[0] for a, b in run))
            weight += evidence / next(needed for least, needed in MIN_EVIDENCE if shift >= least)
        result["evidence"] = round(weight, 2)
        same_lines = sorted(cue[2] for cue in old) == sorted(cue[2] for cue in new)
        if weight >= (SAME_LINES_EVIDENCE if same_lines else 1.0):
            result["verdict"] = "better"
        elif weight <= -1.0:
            result["verdict"] = "worse"
        return result
    needed = MANY_LINES_MIN_SHARE if len(moved) >= MANY_LINES else MIN_SHARE
    if new_share >= needed and new_share - old_share >= MIN_SHARE_GAIN:
        result["verdict"] = "better"
    elif old_share >= needed and old_share - new_share >= MIN_SHARE_GAIN:
        result["verdict"] = "worse"
    return result


def compare_files(
    video: Path, previous: Path, candidate: Path, cache_dir: Path, *, ffmpeg: str, ffprobe: str
) -> dict[str, object]:
    """``compare`` of two prepared SRT files of ``video``. Never raises: without an answer
    ("unknown") the quality numbers decide alone."""
    from ..subtitle_formats import parse_srt
    from ..syncing import extract_embedded_timing_reference

    unknown: dict[str, object] = {"version": VERSION, "verdict": "unknown"}
    if any(path.suffix.casefold() != ".srt" for path in (previous, candidate)):
        return {**unknown, "reason": "not_srt"}
    try:
        reference, info = extract_embedded_timing_reference(
            video, cache_dir, ffmpeg_path=ffmpeg, ffprobe_path=ffprobe
        )
        if reference is None:
            return {**unknown, "reason": str(info.get("reason") or "no_reference_track")}
        return compare(parse_srt(previous), parse_srt(candidate), parse_srt(reference))
    except Exception as exc:  # noqa: BLE001 - a second witness: its failure is no answer
        return {**unknown, "reason": f"error: {exc}"[:200]}


def verdict_of(details: Mapping[str, object] | None) -> tuple[str, str]:
    """The verdict in a preparation's metadata and the words for the subtitle history."""
    value = details.get("timing_agreement") if isinstance(details, Mapping) else None
    if not isinstance(value, Mapping):
        return "", ""
    verdict = str(value.get("verdict") or "")
    lines = value.get("lines")
    if verdict == "better":
        return verdict, f"{lines} lines back on the video's clock"
    if verdict == "worse":
        return verdict, f"{lines} lines would leave the video's clock"
    return verdict, ""
