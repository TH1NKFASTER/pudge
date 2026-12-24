"""New words the iPhone and iPad pick out (Settings → Word colours): the popular ones by Jiten's
frequency rank, and a sentence's only new word. The Mac sends every word's rank in its flags;
what the phone does with it is tested in ios/PudgeCore/Tests/PudgeCoreTests/WordMarksTests.swift."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from pudge import word_lexicon
from pudge.config import AppConfig
from pudge.database import Database
from pudge.iphone_media import RANK_MASK, RANK_SHIFT, paragraph_view, token_flags
from pudge.light_novels import LightNovelError, LightNovelService

TEXT = "猫犬鳥"
TOKENS = [
    {"wordId": 1, "readingIndex": 0, "start": 0, "end": 1},
    {"wordId": 2, "readingIndex": 1, "start": 1, "end": 2},
    {"wordId": 3, "readingIndex": 0, "start": 2, "end": 3},
]
# Parsed before anything but the states was kept: no ranks in the text itself.
OLD = [
    {"wordId": 1, "readingIndex": 0, "knownState": ["new"]},
    {"wordId": 2, "readingIndex": 1, "knownState": ["new"]},
    {"wordId": 3, "readingIndex": 0, "knownState": ["new"]},
]
LEXICON = [
    {"wordId": 1, "readingIndex": 0, "spelling": "猫", "frequencyRank": 1_234},
    {"wordId": 2, "readingIndex": 0, "spelling": "狗", "frequencyRank": 90_000},  # another reading
    {"wordId": 2, "readingIndex": 1, "spelling": "犬", "frequencyRank": 2_000_000},
    {"wordId": 3, "readingIndex": 0, "spelling": "鳥"},  # rank not known
]
LIVE = {"result": [[0], [2, 4], [0]], "decks": [[], [5], [7]]}


def ranks_of(tokens: list) -> list[int]:
    return [token[5] >> RANK_SHIFT for token in tokens]


@pytest.fixture
def reader(tmp_path: Path) -> LightNovelService:
    config = AppConfig()
    config.library.root_dir = tmp_path / "library"
    config.library.database_path = tmp_path / "pudge.sqlite3"
    config.paths.cache_dir = tmp_path / "cache"
    config.library.root_dir.mkdir(parents=True)
    config.paths.cache_dir.mkdir(parents=True)
    service = LightNovelService(config)
    service.save_settings({"jiten_api_key": "key"})
    with service._connection() as conn:
        word_lexicon.remember(conn, LEXICON)
    return service


@pytest.fixture
def phone(tmp_path: Path, reader: LightNovelService):
    from pudge.iphone_service import IPhoneService

    service = IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")

    def parsed() -> dict:
        tokens, vocabulary = reader._provider_scoped_study_payload(
            {"paragraphs": [TEXT], "vocabulary": OLD, "tokens": [TOKENS]}, "jiten"
        )
        return {"paragraphs": [TEXT], "tokens": tokens, "vocabulary": vocabulary}

    service.api = SimpleNamespace(
        light_novels=reader,
        light_novel_chapter=lambda book, index: {
            "chapter_index": index,
            "title": "One",
            "parsing": False,
            **parsed(),
        },
        study_parse_text=lambda text: parsed(),
        study_states=lambda payload: {
            "ok": True,
            "states": reader.jiten_live_states([tuple(pair) for pair in payload["pairs"]], force=True),
        },
    )
    return service


def _jiten(reader: LightNovelService, monkeypatch, answer) -> None:
    def request(action, payload=None):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(reader, "_jiten_request", request)


def test_a_words_rank_stands_beside_its_states_in_the_flags():
    card = {"cardState": ["new"], "studyDeckIds": [], "frequencyRank": 30_000}
    flags = token_flags(card, {"new"}, {"new"})
    assert flags >> RANK_SHIFT == 30_000
    assert flags & ((1 << RANK_SHIFT) - 1) == token_flags({**card, "frequencyRank": None}, {"new"}, {"new"})
    # The rarest words there are fit; nothing spills over.
    assert token_flags({"frequencyRank": 5_000_000}, set(), set()) >> RANK_SHIFT == RANK_MASK
    for unknown in (None, 0, -3, "x", True):
        assert token_flags({"frequencyRank": unknown}, set(), set()) >> RANK_SHIFT == 0
    assert token_flags(None, set(), set()) >> RANK_SHIFT == 0
    # The rank of the reading in the text, never another one's.
    readings = {
        "alternativeReadings": [
            {"readingIndex": 0, "frequencyRank": 7},
            {"readingIndex": 1, "frequencyRank": 9},
        ]
    }
    assert token_flags(readings, set(), set(), 1) >> RANK_SHIFT == 9
    assert token_flags(readings, set(), set(), 2) >> RANK_SHIFT == 0


def test_a_parse_that_has_the_ranks_sends_them():
    vocabulary = [{**row, "frequencyRank": rank} for row, rank in zip(OLD, (5, 60_000, None))]
    view = paragraph_view(TEXT, TOKENS, vocabulary)
    assert ranks_of(view["tokens"]) == [5, 60_000, 0]


def test_texts_split_before_and_live_states_take_the_ranks_kept_of_every_parse(phone, reader, monkeypatch):
    _jiten(reader, monkeypatch, LIVE)
    chapter = phone.media.handle("GET", "/api/v2/media/ln/3/chapters/0", {}, dict)["paragraphs"][0]
    assert ranks_of(chapter["tokens"]) == [1_234, RANK_MASK, 0]
    # The live states are there too (1 is in no deck, 3 in one).
    assert [(token[5] >> 11) & 3 for token in chapter["tokens"]] == [1, 3, 3]
    [line] = phone.media.study_parse({"text": TEXT})["paragraphs"]
    assert ranks_of(line["tokens"]) == [1_234, RANK_MASK, 0]
    # Words of a text saved on the phone before it knew ranks: they come with the states.
    rows = phone.media.study_states({"pairs": [[1, 0], [3, 0], [2, 1]]})["rows"]
    assert [[*row[:2], row[3] >> RANK_SHIFT] for row in rows] == [[1, 0, 1_234], [3, 0, 0], [2, 1, RANK_MASK]]


def test_the_ranks_come_without_jiten_and_never_for_jpdbs_words(phone, reader, monkeypatch):
    _jiten(reader, monkeypatch, LightNovelError("Jiten is unavailable"))
    path = "/api/v2/media/ln/3/chapters/0"
    assert ranks_of(phone.media.handle("GET", path, {}, dict)["paragraphs"][0]["tokens"]) == [
        1_234,
        RANK_MASK,
        0,
    ]
    # jpdb numbers its words otherwise: the same number is another word there.
    monkeypatch.setattr(reader, "study_token_namespace", lambda: "jpdb")
    assert phone.media._word_ranks([(1, 0)]) == {}


def test_a_rank_the_text_has_stays_with_a_fresher_state(phone, reader, monkeypatch):
    _jiten(reader, monkeypatch, LIVE)
    view = paragraph_view(TEXT, TOKENS, [{**row, "frequencyRank": 77} for row in OLD])
    phone.media.live_word_states([view])
    # The lexicon's number where it has one (kept of the latest parse), else the text's.
    assert ranks_of(view["tokens"]) == [1_234, RANK_MASK, 77]


def test_ranks_of_many_words_are_few_queries(reader):
    pairs = [(number, 0) for number in range(1, 1_001)]
    with reader._connection() as conn:
        word_lexicon.remember(
            conn,
            [{"wordId": w, "readingIndex": r, "spelling": "語", "frequencyRank": w * 2} for w, r in pairs],
        )
        asked: list[str] = []
        conn.set_trace_callback(asked.append)
        found = word_lexicon.ranks(conn, pairs * 2)
        conn.set_trace_callback(None)
    assert found == {pair: pair[0] * 2 for pair in pairs}
    assert len([query for query in asked if query.lstrip().startswith("SELECT")]) == 3
