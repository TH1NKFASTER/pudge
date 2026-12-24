"""Light novel lookups: a title that is a number, Hepburn "tch", Google's stand-in translation."""

from __future__ import annotations

from pathlib import Path

import pytest

from pudge.config import AppConfig
from pudge.light_novels import LightNovelError, LightNovelService, _romaji_to_hiragana


def _service(tmp_path: Path) -> LightNovelService:
    cfg = AppConfig()
    cfg.library.root_dir = tmp_path / "library"
    cfg.library.database_path = tmp_path / "pudge.sqlite3"
    cfg.paths.cache_dir = tmp_path / "cache"
    return LightNovelService(cfg)


def _jiten(service: LightNovelService, titles: list[dict], decks: dict[int, dict]) -> None:
    service._jiten_media_type = lambda *_args: 4
    service._jiten_get = lambda _endpoint, _params: {"data": [dict(row) for row in titles]}
    service._jiten_detail_with_subdecks = lambda deck_id: (decks.get(deck_id), [])


def test_a_title_that_is_a_number_is_found_by_its_title(tmp_path: Path) -> None:
    service = _service(tmp_path)
    novel = {"deckId": 4012, "originalTitle": "86―エイティシックス―"}
    _jiten(service, [novel], {86: {"originalTitle": "Another deck"}})

    found = service.search_jiten_books("86")

    assert [row["deckId"] for row in found] == [4012, 86]  # the title first, then deck number 86


def test_a_deck_number_and_a_link_still_give_the_deck(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _jiten(service, [], {95450: {"originalTitle": "Invented"}})
    assert [row["deckId"] for row in service.search_jiten_books("95450")] == [95450]
    link = "https://jiten.moe/decks/media/95450/detail"
    assert [row["deckId"] for row in service.search_jiten_books(link)] == [95450]
    with pytest.raises(LightNovelError):
        service.search_jiten_books("95451")


def test_a_title_is_found_when_no_deck_has_that_number(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _jiten(service, [{"deckId": 4012, "originalTitle": "86―エイティシックス―"}], {})
    assert [row["deckId"] for row in service.search_jiten_books("86")] == [4012]


@pytest.mark.parametrize(
    ("romaji", "kana"),
    [("Botchan", "ぼっちゃん"), ("Matcha", "まっちゃ"), ("Kocchi", "こっち"), ("Tachibana", "たちばな")],
)
def test_a_name_with_tch_has_a_reading(romaji: str, kana: str) -> None:
    assert _romaji_to_hiragana(romaji) == kana


def test_googles_translation_stands_in_only_while_the_llm_does_not_answer(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    service.save_settings({"google_translate": True})
    sent: list[str] = []
    monkeypatch.setattr(service, "_translate_online", lambda text, _target: sent.append(text) or "google's")
    assert service.translate_selection("猫だ", "前の文")["provider"] == "google"  # the LLM is off

    asked: list[str] = []

    def down(text, *_args):
        asked.append(text)
        raise RuntimeError("not running")

    service.config.llm.enabled = True
    monkeypatch.setattr(service, "_translate_local_llm", down)
    for _ in range(3):
        assert service.translate_selection("猫だ", "前の文")["translation"] == "google's"
    assert (len(sent), len(asked)) == (1, 1)  # nothing goes to Google again, the LLM rests a while

    service._llm_translation_retry_at = 0.0
    monkeypatch.setattr(service, "_translate_local_llm", lambda *_args: "the model's")
    assert service.translate_selection("猫だ", "前の文")["translation"] == "the model's"
    again = service.translate_selection("猫だ", "前の文")
    assert (again["translation"], again["provider"], again["cached"]) == ("the model's", "local_llm", True)
