"""Review round 8 (study): a grade that may have reached Jiten is not sent twice.

* The reader's re-grade of a word whose earlier grade had an unknown outcome went again
  under that grade's attempt id, but when this re-grade was held back (Pudge's Jiten budget,
  the breaker, or Jiten's 429) the earlier attempt was forgotten: the next grade got a new
  id, and Jiten counted the word twice when the first grade had landed.
* A 429 to a grade is "not sent" (Jiten took nothing), like Pudge's own hold-backs.
Invented data only.
"""

from __future__ import annotations

import httpx
import pytest

from pudge.light_novels import JitenUnavailableError
from pudge.review_providers import JitenReviewProvider, ReviewNotSent, ReviewOutcomeUnknown
from test_fix_jiten_once_translation_cost import _service


class Reviews:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.attempts: list[str] = []

    def __call__(self, word_id, reading_index, grade, *, attempt_id, **_kw):
        self.attempts.append(attempt_id)
        outcome = self.outcomes.pop(0) if self.outcomes else "ok"
        if outcome == "unknown":
            raise ReviewOutcomeUnknown("jiten", attempt_id, "timed out")
        if outcome == "held":
            raise ReviewNotSent("Jiten is busy", retry_after=20.0)
        return {"ok": True, "outcome": "confirmed", "provider": "jiten", "attempt_id": attempt_id}


def test_a_held_back_regrade_keeps_the_earlier_attempt(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    reviews = Reviews("unknown", "held", "ok")
    monkeypatch.setattr("pudge.light_novels.JitenReviewProvider.submit_review", reviews)

    def review(attempt):
        return service.study_action(
            "jiten", "review", 120, 2, grade="good", attempt_id=attempt, id_namespace="jiten"
        )

    assert review("ui-1")["outcome"] == "unknown"
    with pytest.raises(JitenUnavailableError) as held:
        review("ui-2")
    assert held.value.reason == "rate_limited" and held.value.retry_after == 20.0
    assert review("ui-3")["outcome"] == "confirmed"
    assert reviews.attempts == ["ui-1", "ui-1", "ui-1"]


def test_a_429_to_a_grade_is_not_sent(monkeypatch) -> None:
    def request(method, url, **_kwargs):
        return httpx.Response(429, headers={"Retry-After": "30"}, request=httpx.Request(method, url))

    monkeypatch.setattr("pudge.review_providers.jiten_client.request", request)
    with pytest.raises(ReviewNotSent) as refused:
        JitenReviewProvider("jiten-token").submit_review(120, 2, "good", attempt_id="ui-1")
    assert refused.value.retry_after == 30.0


def test_the_sidebar_resends_an_unknown_grade_under_its_attempt() -> None:
    from types import SimpleNamespace

    from pudge.web_app import WebAppApi

    attempts: list[str] = []
    outcomes = ["unknown", "ok", "ok"]

    class LightNovels:
        def settings(self):
            return SimpleNamespace(review_mode="native")

        def strict_review_submit(self, word_id, reading_index, grade, *, attempt_id):
            attempts.append(attempt_id)
            if outcomes.pop(0) == "unknown":
                raise ReviewOutcomeUnknown("jiten", attempt_id, "timed out")
            return {"provider": "jiten"}

    api = WebAppApi.__new__(WebAppApi)
    api.light_novels = LightNovels()
    first = api.sidebar_due_review_submit(120, 2, "good", "page-1")
    assert (first["ok"], first["outcome"], first["attempt_id"]) == (False, "unknown", "page-1")
    assert api.sidebar_due_review_submit(120, 2, "good", "page-2")["outcome"] == "confirmed"
    assert api.sidebar_due_review_submit(120, 2, "good", "page-3")["outcome"] == "confirmed"
    assert attempts == ["page-1", "page-1", "page-3"]


def test_a_light_novel_volume_never_rolls_the_series_anilist_progress_back(tmp_path) -> None:
    import time

    from pudge.light_novels import LightNovelService
    from test_fix_rv5_readers import _cfg

    service = LightNovelService(_cfg(tmp_path))
    try:
        books = []
        for volume in (1, 2, 3):
            source = tmp_path / f"巻{volume}.txt"
            source.write_text(f"第{volume}巻の本文。\n" * 50, encoding="utf-8")
            books.append(int(service.import_file(source)["id"]))
        with service._connection() as conn:  # bound while the AniList entry was PLANNING
            for volume, book in enumerate(books, 1):
                conn.execute(
                    "UPDATE ln_books SET anilist_id=77,anilist_status='PLANNING',anilist_progress_volumes=0,"
                    "anilist_total_volumes=10,volume=? WHERE id=?",
                    (volume, book),
                )
        service.config.anilist.enabled = True
        service.config.anilist.access_token = "invented-token"
        sent: list[tuple[int, str]] = []
        service._save_anilist_volume = lambda media, progress, status=None: (  # type: ignore[method-assign]
            sent.append((int(progress), str(status))) or {"status": status}
        )

        def wait(count: int) -> None:
            deadline = time.monotonic() + 5
            while len(sent) < count and time.monotonic() < deadline:
                time.sleep(0.01)

        service.finish_volume(books[1])  # volume 2
        wait(1)
        assert sent[-1] == (2, "CURRENT")
        assert service.book(books[2])["anilist_progress_volumes"] == 2  # the series' progress
        service.finish_volume(books[0])  # volume 1 again: AniList stays at 2
        wait(2)
        assert sent[-1] == (2, "CURRENT")
        with service._connection() as conn:  # a row bound before the others were finished
            conn.execute(
                "UPDATE ln_books SET anilist_status='',anilist_progress_volumes=0 WHERE id=?", (books[2],)
            )
        service.open_book(books[2])
        wait(3)
        assert sent[-1] == (2, "CURRENT")  # not 0
    finally:
        service.close()
