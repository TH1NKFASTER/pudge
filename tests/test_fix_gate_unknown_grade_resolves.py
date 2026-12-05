"""A gate grade whose answer never came is settled later instead of staying "not counted".

A POST /srs/review that times out may still have graded the card, so Pudge never just
sends it again. It used to leave the card out for good ("1 ambiguous attempt not
counted"). Now, a little later, Jiten's review history says whether the grade landed: if
it did, the card counts; if not, the same grade goes again under the same clientRequestId
(Jiten answers a repeated id from its cache). The page picks the new count up and opens
the episode once the quota is met. The grade waits 15 s for Jiten instead of 30 s, and a
check before the grade that got no answer is sent again instead of dropping the card.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

import pudge.web_app as web_app_module
from pudge import jiten_client
from pudge.light_novels import STRICT_REVIEW_TIMEOUT_SECONDS, JitenUnavailableError, LightNovelService
from pudge.review_providers import (
    JitenReviewProvider,
    ReviewLookupFailed,
    ReviewOutcomeUnknown,
    ReviewProviderError,
)
from pudge.review_unknown import resolve_unknown_review
from test_fix_gate_save_queue import QUEUE_GATE, QUEUE_VIEW
from test_v227_r5_review_gate_cover_escape import FakeStudyService, _api

SENT_AT = 1_795_287_300.0  # 2026-11-21T18:55:00Z


def _jiten(monkeypatch, *, history, review=None):
    """Route Jiten requests to ``history`` (GET review-history) and ``review`` (POST)."""
    calls: list[tuple[str, str, dict]] = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        req = httpx.Request(method, url)
        if "/srs/review-history/" in url:
            answer = history() if callable(history) else history
        elif url.endswith("/srs/review"):
            answer = review(kwargs) if callable(review) else review
        else:
            raise AssertionError(url)
        if isinstance(answer, Exception):
            raise answer
        status, body = answer
        return httpx.Response(status, json=body, request=req)

    monkeypatch.setattr(jiten_client, "request", request)
    return calls


def _history(times=(), *, count=None, last=None):
    reviews = [{"rating": 3, "reviewDateTime": stamp} for stamp in times]
    reviews += [{"rating": 3}] * max(0, (count or 0) - len(reviews))
    return 200, {"card": {"state": 2, "lastReview": last}, "reviews": reviews}


def _service():
    service = object.__new__(LightNovelService)
    service.settings = lambda: SimpleNamespace(study_backend="jiten", jiten_api_key="jiten-token")
    service.invalidate_jiten_live_state = lambda *_args: None
    return service


# 1. The provider can tell whether a grade landed.


def test_a_review_counts_as_landed_by_count_or_by_its_time(monkeypatch) -> None:
    provider = JitenReviewProvider("jiten-token")
    _jiten(monkeypatch, history=_history(count=4))
    assert provider.reviewed_since(7, 0, since=SENT_AT, review_count_before=3) is True
    assert provider.reviewed_since(7, 0, since=SENT_AT, review_count_before=4) is False

    _jiten(monkeypatch, history=_history(["2026-11-20T10:00:00Z", "2026-11-21T18:55:02.1234567Z"]))
    assert provider.reviewed_since(7, 0, since=SENT_AT) is True
    _jiten(monkeypatch, history=_history(["2026-11-20T10:00:00Z"], last="2026-11-20T10:00:00Z"))
    assert provider.reviewed_since(7, 0, since=SENT_AT) is False
    _jiten(monkeypatch, history=_history(last="2026-11-21T18:54:30Z"))  # a Mac clock a little ahead
    assert provider.reviewed_since(7, 0, since=SENT_AT) is True


def test_a_history_read_without_an_answer_is_a_lookup_failure(monkeypatch) -> None:
    provider = JitenReviewProvider("jiten-token")
    for answer in (httpx.ReadTimeout("slow"), (503, {}), (429, {})):
        _jiten(monkeypatch, history=answer)
        with pytest.raises(ReviewLookupFailed):
            provider.lookup_state(7, 0)
    _jiten(monkeypatch, history=(404, {"message": "no card"}))
    with pytest.raises(ReviewProviderError) as refused:
        provider.lookup_state(7, 0)
    assert not isinstance(refused.value, ReviewLookupFailed)


# 2. Submitting: the grade waits 15 s, and an unknown outcome carries what a check needs.


def test_a_grade_that_gets_no_answer_carries_the_count_before_it(monkeypatch) -> None:
    calls = _jiten(monkeypatch, history=_history(count=3), review=httpx.ReadTimeout("slow"))
    with pytest.raises(ReviewOutcomeUnknown) as unknown:
        _service().strict_review_submit(7, 0, "good", attempt_id="attempt-1")
    assert unknown.value.review_count_before == 3
    assert unknown.value.attempted_at > 0
    post = [kwargs for method, _url, kwargs in calls if method == "POST"]
    assert post[0]["timeout"] == STRICT_REVIEW_TIMEOUT_SECONDS == 15.0


def test_a_check_before_the_grade_without_an_answer_sends_the_grade_again_later(monkeypatch) -> None:
    calls = _jiten(monkeypatch, history=httpx.ConnectError("down"), review=(200, {}))
    with pytest.raises(JitenUnavailableError) as held:
        _service().strict_review_submit(7, 0, "good", attempt_id="attempt-1")
    assert held.value.retry_after > 0  # the page's "retry": the card stays, its grade too
    assert not [call for call in calls if call[0] == "POST"]


# 3. Settling: found in the history, or sent again under the same id.


def test_a_grade_found_in_the_history_is_not_sent_again(monkeypatch) -> None:
    calls = _jiten(monkeypatch, history=_history(count=4), review=(200, {}))
    result = _service().strict_review_resolve(
        7, 0, "good", attempt_id="attempt-1", attempted_at=SENT_AT, review_count_before=3
    )
    assert result["outcome"] == "confirmed" and result["resolution"] == "found"
    assert not [call for call in calls if call[0] == "POST"]


def test_a_grade_missing_from_the_history_goes_again_with_the_same_request_id(monkeypatch) -> None:
    calls = _jiten(monkeypatch, history=_history(count=3), review=(200, {"ok": True}))
    result = _service().strict_review_resolve(
        7, 0, "good", attempt_id="attempt-1", attempted_at=SENT_AT, review_count_before=3
    )
    assert result["outcome"] == "confirmed" and result["resolution"] == "resent"
    bodies = [kwargs["json"] for method, _url, kwargs in calls if method == "POST"]
    assert bodies == [{"wordId": 7, "readingIndex": 0, "rating": 3, "clientRequestId": "attempt-1"}]


def _unknown(count_before=3):
    exc = ReviewOutcomeUnknown("jiten", "attempt-1", "timed out")
    exc.review_count_before = count_before
    exc.attempted_at = SENT_AT
    return exc


class _Logger:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message, *args):
        self.lines.append(message % args)

    warning = info


def test_checks_go_on_until_jiten_answers_then_the_card_counts() -> None:
    answers = [
        ReviewOutcomeUnknown("jiten", "attempt-1", "again"),
        JitenUnavailableError("down"),
        {"outcome": "confirmed", "resolution": "resent"},
    ]
    asked, counted, waits = [], [], []

    def resolve(*args, **kwargs):
        asked.append(kwargs)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    logger = _Logger()
    outcome = resolve_unknown_review(
        SimpleNamespace(strict_review_resolve=resolve),
        logger,
        word_id=7,
        reading_index=0,
        grade="good",
        unknown=_unknown(),
        still_unknown=lambda: True,
        confirm=counted.append,
        label="gate=1:3",
        delays=(20.0, 60.0, 180.0, 600.0),
        sleep=waits.append,
    )
    assert outcome == "counted" and counted == [{"outcome": "confirmed", "resolution": "resent"}]
    assert waits == [20.0, 60.0, 180.0]
    assert {kwargs["attempt_id"] for kwargs in asked} == {"attempt-1"}
    assert asked[0]["review_count_before"] == 3 and asked[0]["attempted_at"] == SENT_AT
    assert any("review_unknown.counted" in line and "resolution=resent" in line for line in logger.lines)


def test_a_card_no_longer_unknown_or_refused_is_left_alone() -> None:
    service = SimpleNamespace(strict_review_resolve=lambda *a, **k: pytest.fail("asked Jiten"))
    common = dict(
        word_id=7, reading_index=0, grade="good", unknown=_unknown(), label="x", sleep=lambda _s: None
    )
    assert (
        resolve_unknown_review(service, _Logger(), still_unknown=lambda: False, confirm=pytest.fail, **common)
        == "dropped"
    )

    from pudge.light_novels import LightNovelError

    def refuse(*_a, **_k):
        raise LightNovelError("card not due")

    refused = SimpleNamespace(strict_review_resolve=refuse)
    assert (
        resolve_unknown_review(refused, _Logger(), still_unknown=lambda: True, confirm=pytest.fail, **common)
        == "refused"
    )


# 4. The gate before an episode counts the card once it is settled.


class _SlowJitenService(FakeStudyService):
    def __init__(self) -> None:
        super().__init__()
        self.resolved: list[tuple] = []

    def strict_review_resolve(self, word_id, reading_index, grade, **kwargs):
        self.resolved.append((word_id, reading_index, grade, kwargs["attempt_id"]))
        return {"ok": True, "outcome": "confirmed", "resolution": "found"}


def test_the_gate_counts_a_grade_once_jiten_shows_it_landed(tmp_path: Path, monkeypatch) -> None:
    service = _SlowJitenService()
    api, video, _ = _api(tmp_path, count=2, service=service)
    api.logger = _Logger()
    api.REVIEW_UNKNOWN_RESOLVE_DELAYS = (0.0,)
    later = []
    monkeypatch.setattr(
        web_app_module,
        "resolve_unknown_review_later",
        lambda ln, logger, **kwargs: later.append((ln, logger, kwargs)),
    )
    api.review_gate_begin(str(video))
    service.unknown_words.add(10)

    first = api.review_gate_review(str(video), 10, 0, "good", "attempt-1")
    assert first["outcome"] == "unknown" and first["unknown_card_keys"] == ["10:0"]
    second = api.review_gate_review(str(video), 20, 1, "good", "attempt-2")
    assert second["completed"] == 1 and second["blocking"] is True

    ln, logger, kwargs = later[0]
    assert (
        kwargs["word_id"] == 10 and kwargs["grade"] == "good" and kwargs["unknown"].attempt_id == "attempt-1"
    )
    assert resolve_unknown_review(ln, logger, **{**kwargs, "sleep": lambda _s: None}) == "counted"

    status = api.review_gate_status(str(video))
    assert status["completed"] == 2 and status["unknown_card_keys"] == [] and status["granted"] is True
    assert service.resolved == [(10, 0, "good", "attempt-1")]
    assert any("review_gate.unknown_counted" in line for line in api.logger.lines)


# 5. The page shows the grade as waiting for Jiten and opens the episode once it counts.

UNKNOWN_GATE = (
    QUEUE_GATE
    + r"""
window.UNKNOWN = [];
window.unknownStatus = () => ({supported: true, blocking: window.GATE_DONE < window.REQUIRED, granted: window.GATE_DONE >= window.REQUIRED,
  required: window.REQUIRED, completed: window.GATE_DONE, remaining: window.REQUIRED - window.GATE_DONE, episode: 3,
  unknown_card_keys: [...window.UNKNOWN]});
__api.review_gate_status = async () => unknownStatus();
"""
)


def test_the_page_waits_for_the_unsettled_grade_and_then_opens_the_episode(page) -> None:
    result = page.run(
        QUEUE_VIEW
        + r"""
        window.REQUIRED = 2;
        await startPlay(EPISODE); await __tick(20);
        await gradeGood();
        window.UNKNOWN = ['1:0'];
        await answer({ok: false, outcome: 'unknown', ...unknownStatus()});
        await gradeGood(); await answer(); await __tick(20);
        const out = {waiting: {open: PudgeReviewGate.isOpen(), status: status()},
                     text: of(1, 2) + ' • ' + PudgeI18n.tn('gate.ambiguousAttemptsNotCounted', 1)};
        await __tick(5100);
        out.stillOpen = PudgeReviewGate.isOpen();              // nothing settled yet: still waiting
        window.UNKNOWN = []; window.GATE_DONE = 2;              // Pudge found the grade in Jiten
        await __tick(5100);
        out.open = PudgeReviewGate.isOpen();
        out.toast = PudgeI18n.t('gate.reviewOutcomeIsUnknownIt');
        return out;
        """,
        before=UNKNOWN_GATE,
    )
    out = result.value
    assert out["waiting"] == {"open": True, "status": out["text"]}
    assert "Jiten" in out["text"] and "ambiguous" not in out["text"]
    assert out["stillOpen"] is True
    assert out["open"] is False and result.calls_of("play")
    assert len(result.calls_of("review_gate_status")) >= 2
    assert "again" in out["toast"]


# 6. The light-novel / manga gate does the same, and the page can ask for its count.


def test_a_reading_gate_grade_counts_once_settled_and_its_status_says_so(monkeypatch) -> None:
    import threading

    import pudge.content_review as content_review_module
    from pudge.content_review import ContentReviewService
    from pudge.review_gate import ContentReviewIdentity, ReviewGateStore
    from pudge.review_providers import credential_account_key
    from test_review_gate_episode_due import _State

    identity = ContentReviewIdentity("ln", "1:0:/book.epub", "rev", 0)
    account = credential_account_key("jiten", "jiten-token")

    def submit(*_args, **_kwargs):
        raise _unknown()

    novels = SimpleNamespace(
        settings=lambda: SimpleNamespace(
            study_backend="jiten", jiten_api_key="jiten-token", review_mode="native"
        ),
        strict_review_submit=submit,
        strict_review_resolve=lambda *a, **k: {"ok": True, "outcome": "confirmed", "resolution": "resent"},
    )
    service = ContentReviewService.__new__(ContentReviewService)
    service.api = SimpleNamespace(light_novels=novels, logger=_Logger(), REVIEW_UNKNOWN_RESOLVE_DELAYS=(0.0,))
    service.store = ReviewGateStore(_State(), prefix="content_review:v1")
    service.lock = threading.RLock()
    service.source = lambda *_args, **_kwargs: (identity, "")
    service.sessions = {
        "t": {
            "identity": identity,
            "kind": "ln",
            "book_id": 1,
            "part": 0,
            "account": account,
            "required": 1,
            "keys": {"7:0"},
        }
    }
    later = []
    monkeypatch.setattr(
        content_review_module,
        "resolve_unknown_review_later",
        lambda ln, logger, **kw: later.append((ln, logger, kw)),
    )

    first = service.review("t", 7, 0, "good", "attempt-1")
    assert first["outcome"] == "unknown" and first["blocking"] is True
    assert service.status("t")["unknown_card_keys"] == ["7:0"]

    ln, logger, kwargs = later[0]
    assert kwargs["delays"] == (0.0,) and kwargs["expected_account_key"] == account
    assert resolve_unknown_review(ln, logger, **{**kwargs, "sleep": lambda _s: None}) == "counted"
    status = service.status("t")
    assert status["blocking"] is False and status["granted"] is True and status["unknown_card_keys"] == []
