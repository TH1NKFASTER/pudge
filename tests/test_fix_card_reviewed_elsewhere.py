"""A review card that waited on the Mac and was reviewed on a phone or on Jiten's own page meanwhile was
graded a second time (the check before a grade looked at the card's state only), two gates could send a
grade of the same card at the same moment, and an Undo long after its grade took back whichever review
of the card was the last one."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from pudge import light_novels
from pudge.light_novels import JitenUnavailableError, LightNovelError, LightNovelService


def _iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).isoformat().replace("+00:00", "Z")


class _Jiten:
    """One card on Jiten: its reviews as (time, grade)."""

    def __init__(self) -> None:
        self.reviews: list[tuple[float, str]] = [(time.time() - 5 * 86400, "good")]
        self.hold: threading.Event | None = None
        self.asked = 0

    def provider(self, _key: str) -> _Jiten:
        return self

    def list_strict_review_candidates(self, **_options):
        return {"cards": [{"wordId": 7, "readingIndex": 0, "pudgeCardKey": "7:0"}], "account_key": "a"}

    def lookup_state(self, _word: int, _reading: int):
        self.asked += 1
        return {
            "exists": True,
            "previously_reviewed": True,
            "state": 2,
            "review_count": len(self.reviews),
            "last_review": _iso(self.reviews[-1][0]),
        }

    validate_strict_review_candidate = lookup_state

    def submit_review(self, _word: int, _reading: int, grade: str, **_options):
        if self.hold is not None:
            self.hold.wait(5)
        self.reviews.append((time.time(), grade))
        return {"ok": True}

    def undo_review(self, _word: int, _reading: int):
        return {"ok": True, "undone": self.reviews.pop()}


@pytest.fixture
def jiten(monkeypatch):
    jiten = _Jiten()
    monkeypatch.setattr(light_novels, "JitenReviewProvider", jiten.provider)
    return jiten


@pytest.fixture
def service():
    service = LightNovelService.__new__(LightNovelService)
    service.settings = lambda: SimpleNamespace(study_backend="jiten", jiten_api_key="synthetic-key")
    service.cache_jiten_words = lambda cards, **_options: cards
    service.jiten_card_media = lambda pairs: {}
    service._word_repository = lambda: SimpleNamespace(put=lambda *a: None)
    service.invalidate_jiten_live_state = lambda *a: None
    return service


def _offer(service, minutes_ago: float) -> None:
    service.note_offered([{"wordId": 7, "readingIndex": 0}], time.time() - minutes_ago * 60)


def test_a_card_reviewed_on_a_phone_while_it_waited_is_not_graded_again(service, jiten) -> None:
    _offer(service, minutes_ago=40)
    jiten.reviews.append((time.time() - 10 * 60, "good"))
    with pytest.raises(LightNovelError) as refused:
        service.strict_review_submit(7, 0, "easy", attempt_id="a1")
    assert not isinstance(refused.value, JitenUnavailableError)  # not sent again: another card comes
    assert [grade for _at, grade in jiten.reviews] == ["good", "good"]
    # Jiten offers it again later (it came due): graded as ever.
    service.strict_review_candidates(required=1)
    service.strict_review_submit(7, 0, "easy", attempt_id="a2")
    assert jiten.reviews[-1][1] == "easy"


def test_a_card_nobody_touched_is_graded(service, jiten) -> None:
    _offer(service, minutes_ago=300)
    service.strict_review_submit(7, 0, "good", attempt_id="a1")
    assert len(jiten.reviews) == 2


def test_two_devices_grading_the_card_at_once_send_one_grade(service, jiten) -> None:
    _offer(service, minutes_ago=30)
    jiten.hold = threading.Event()
    first = threading.Thread(
        target=service.strict_review_submit, args=(7, 0, "good"), kwargs={"attempt_id": "a"}
    )
    first.start()
    deadline = time.monotonic() + 5
    while not service._review_moments()["sending"] and time.monotonic() < deadline:
        time.sleep(0.01)
    with pytest.raises(JitenUnavailableError) as waits:
        service.strict_review_submit(7, 0, "again", attempt_id="b")
    assert waits.value.retry_after > 0
    jiten.hold.set()
    first.join(5)
    with pytest.raises(LightNovelError):  # the page sends it again: reviewed by then
        service.strict_review_submit(7, 0, "again", attempt_id="b")
    assert [grade for _at, grade in jiten.reviews] == ["good", "good"]


def test_undo_takes_back_the_grade_given_here_only(service, jiten, monkeypatch) -> None:
    _offer(service, minutes_ago=1)
    service.strict_review_submit(7, 0, "again", attempt_id="a1")
    asked = jiten.asked
    assert service.strict_review_undo(7, 0)["undone"][1] == "again"
    assert jiten.asked == asked  # at once, without asking first

    service.strict_review_submit(7, 0, "again", attempt_id="a2")
    card = service._review_card(7, 0)
    service._review_moments()["graded"][card] -= 3600  # an hour ago
    jiten.reviews[-1] = (time.time() - 3600, "again")
    jiten.reviews.append((time.time() - 60, "easy"))  # and once more on the phone
    with pytest.raises(LightNovelError):
        service.strict_review_undo(7, 0)
    jiten.reviews.pop()
    assert service.strict_review_undo(7, 0)["undone"][1] == "again"


def test_the_offered_cards_are_a_bounded_list(service) -> None:
    service.note_offered([{"wordId": n, "readingIndex": 0} for n in range(1, 5001)], 1.0)
    offered = service._review_moments()["offered"]
    assert len(offered) == 4000 and next(iter(offered))[1] == 1001
