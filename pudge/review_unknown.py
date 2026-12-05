"""Settle review-gate grades whose outcome stayed unknown, in the background.

A grade's POST can time out (or lose its connection) after Jiten got it. Such a card
used to stay "not counted" for good. A little later Jiten's review history says whether
the grade landed: if it did, the card counts; if not, the same grade goes again under the
same ``clientRequestId`` (Jiten answers a repeated id from its cache, so a grade that
landed late is still saved only once).
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from .light_novels import JitenUnavailableError, LightNovelError
from .review_providers import ReviewOutcomeUnknown

# Seconds to wait before each check. The first wait gives a request Jiten is still working
# on time to land (its POST had already waited for its whole timeout).
RESOLVE_DELAYS: tuple[float, ...] = (20.0, 60.0, 180.0, 600.0)


def resolve_unknown_review(
    light_novels: Any,
    logger: Any,
    *,
    word_id: int,
    reading_index: int,
    grade: str,
    unknown: ReviewOutcomeUnknown,
    still_unknown: Callable[[], bool],
    confirm: Callable[[dict[str, Any]], None],
    label: str,
    expected_account_key: str | None = None,
    delays: tuple[float, ...] = RESOLVE_DELAYS,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Check, and resend when needed, until the grade is counted or the checks run out.

    Returns ``"counted"``, ``"dropped"`` (no longer unknown: undone, granted or gone),
    ``"refused"`` (Jiten refused the card) or ``"gave_up"``."""
    card = f"{int(word_id)}:{int(reading_index)}"
    attempt = str(getattr(unknown, "attempt_id", "") or "")
    for number, delay in enumerate(delays, 1):
        sleep(float(delay))
        if not still_unknown():
            logger.info("SKIP step=review_unknown.resolve %s card=%s reason=no_longer_unknown", label, card)
            return "dropped"
        try:
            result = light_novels.strict_review_resolve(
                int(word_id),
                int(reading_index),
                str(grade),
                attempt_id=attempt,
                attempted_at=float(getattr(unknown, "attempted_at", 0.0) or 0.0),
                review_count_before=getattr(unknown, "review_count_before", None),
                expected_account_key=expected_account_key,
            )
        except (ReviewOutcomeUnknown, JitenUnavailableError) as exc:
            logger.info(
                "EVENT review_unknown.still_unknown %s card=%s check=%s error=%s",
                label,
                card,
                number,
                str(exc)[:160],
            )
            continue
        except LightNovelError as exc:
            logger.warning(
                "FAIL step=review_unknown.resolve %s card=%s outcome=refused error=%s", label, card, exc
            )
            return "refused"
        except Exception as exc:  # noqa: BLE001 - a check that broke: try again later
            logger.warning(
                "FAIL step=review_unknown.resolve %s card=%s check=%s error=%r", label, card, number, exc
            )
            continue
        if not still_unknown():
            return "dropped"
        confirm(result if isinstance(result, dict) else {})
        logger.info(
            "EVENT review_unknown.counted %s card=%s resolution=%s check=%s",
            label,
            card,
            (result or {}).get("resolution", "") if isinstance(result, dict) else "",
            number,
        )
        return "counted"
    logger.warning(
        "FAIL step=review_unknown.resolve %s card=%s outcome=gave_up checks=%s", label, card, len(delays)
    )
    return "gave_up"


def resolve_unknown_review_later(light_novels: Any, logger: Any, **kwargs: Any) -> threading.Thread | None:
    """``resolve_unknown_review`` on a daemon thread (None when the service cannot resolve)."""
    if not callable(getattr(light_novels, "strict_review_resolve", None)):
        return None
    thread = threading.Thread(
        target=resolve_unknown_review,
        args=(light_novels, logger),
        kwargs=kwargs,
        name="pudge-review-unknown",
        daemon=True,
    )
    thread.start()
    return thread
