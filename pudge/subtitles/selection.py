from __future__ import annotations

from typing import Any, Mapping


_CONFIDENCE_RANK = {"rejected": 0, "unknown": 0, "C": 1, "B": 2, "A": 3}


def upgrade_is_better(
    previous: Mapping[str, Any] | None,
    candidate: Mapping[str, Any] | None,
    *,
    minimum_gain: float,
) -> tuple[bool, str]:
    """Compare how well the lines sit, never what the files are called.

    The identity part of the score (name, Jimaku entry: up to 25 points) says nothing about the
    timing, and the results of some versions lack it: a right new file (63 points) did not replace
    an old one with minutes of lines off (85)."""

    def timing_score(quality: Mapping[str, Any]) -> float:
        return float(quality.get("score") or 0.0) - float(quality.get("identity_score") or 0.0)

    if not candidate or not bool(candidate.get("accepted")):
        return False, "candidate quality gate failed"
    candidate_rank = _CONFIDENCE_RANK.get(str(candidate.get("confidence") or "unknown"), 0)
    if not previous:
        return True, "first measured subtitle quality"
    previous_rank = _CONFIDENCE_RANK.get(str(previous.get("confidence") or "unknown"), 0)
    if candidate_rank < previous_rank:
        return False, "alignment confidence would decrease"
    gain = timing_score(candidate) - timing_score(previous)
    if candidate_rank > previous_rank and gain >= 0:
        return True, f"confidence improved; quality +{gain:.1f}"
    if gain >= max(0.0, float(minimum_gain)):
        return True, f"quality improved by {gain:.1f}"
    return False, f"quality gain {gain:.1f} is below {minimum_gain:.1f}"
