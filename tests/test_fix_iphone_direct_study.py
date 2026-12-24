"""Study on the iPhone without the Mac, with the user's own Jiten or jpdb key; jpdb with the Mac.

* With the Mac every lookup and grade goes through it (one rate limit, one word cache, the
  review counts before an episode). When it cannot be reached, a key saved in the phone's
  Settings (its Keychain, never sent to the Mac) sends a tapped word's lookup and its grade
  to Jiten or jpdb itself; the grades are told to the Mac when it answers again
  (``study/direct``: it forgets its cached state of those words, nothing is sent twice).
* jpdb as the Mac's study provider: the phone's texts carry jpdb's word IDs (vid, sid). The Mac
  asked Jiten for them (another word's meanings) and sent their grades as Jiten's (refused);
  now the word card, the offline words, the live states and the grades use jpdb, and the study
  options say whose IDs they are (``namespace``).
Invented words only. The Swift runs in Xcode / ``swift test`` (DirectStudyTests).
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from source_policy import source
from test_iphone_media import _api, service  # noqa: F401 - service is a fixture


def _jpdb_reader(words, states=None, calls=None):
    def jpdb_words(pairs):
        if calls is not None:
            calls.append(list(pairs))
        return [words[tuple(pair)] for pair in pairs if tuple(pair) in words]

    return SimpleNamespace(
        settings=lambda: SimpleNamespace(study_backend="jpdb", review_mode="native"),
        study_token_namespace=lambda: "jpdb",
        jpdb_words=jpdb_words,
        jpdb_live_states=lambda pairs: states or [],
    )


CAT = {
    "wordId": 1234,
    "readingIndex": 5,
    "spelling": "猫",
    "reading": "ねこ",
    "meanings": ["cat", "feline"],
    "frequencyRank": 300,
    "states": ["learning"],
    "cardState": ["learning"],
    "inDeck": True,
    "normalizedState": "young",
    "rawStateLabel": "learning",
    "dictionary_complete": True,
}


def test_a_jpdb_word_is_looked_up_in_jpdb(service):  # noqa: F811
    calls = []
    service.api = _api(
        light_novels=_jpdb_reader({(1234, 5): CAT}, calls=calls),
        study_word=lambda card: pytest.fail("a jpdb ID was asked of Jiten"),
    )
    word = service.media.study_word({"wordId": 1234, "readingIndex": 5, "surface": "猫"})
    assert word["spelling"] == "猫" and word["reading"] == "ねこ" and word["meanings"] == ["cat", "feline"]
    assert word["state"] == 1 and word["frequencyRank"] == 300 and word["complete"] is True
    assert calls == [[(1234, 5)]]
    # The offline words of a download, likewise.
    items = service.media.study_words({"pairs": [[1234, 5], [99, 0]]})["items"]
    assert [item["wordId"] for item in items] == [1234]


def test_grades_of_jpdb_words_go_as_jpdb_and_options_say_whose_ids(service):  # noqa: F811
    sent = []
    service.api = _api(
        light_novels=_jpdb_reader({}),
        study_action=lambda payload: sent.append(payload) or {"ok": True},
        study_decks=lambda backend: [],
        study_deck_preference=lambda backend: {"deck_id": ""},
    )
    service.media.study_action(
        {"action": "review", "wordId": 1234, "readingIndex": 5, "grade": "okay", "attemptId": "a" * 32}
    )
    assert sent[0]["id_namespace"] == "jpdb" and sent[0]["backend"] == "jpdb"
    options = service.media.study_options()
    assert options["namespace"] == "jpdb"
    assert [g["id"] for g in options["grades"]] == ["nothing", "something", "hard", "okay", "easy"]
    # Jiten as before (an older reader without the method: Jiten).
    service.api = _api(study_decks=lambda backend: [], study_deck_preference=lambda backend: {"deck_id": ""})
    assert service.media.study_options()["namespace"] == "jiten"


def test_jpdb_words_get_their_live_states(service):  # noqa: F811
    row = {"ok": True, "wordId": 1234, "readingIndex": 5, "states": ["known"], "normalizedState": "mature"}
    service.api = _api(
        light_novels=_jpdb_reader({}, states=[row, {"ok": False, "wordId": 7, "readingIndex": 0}])
    )
    found = service.media._live_states([(1234, 5), (7, 0)])
    assert list(found) == [(1234, 5)]


def test_grades_sent_without_the_mac_are_told_to_it(service):  # noqa: F811
    forgotten = []
    service.api = _api(
        light_novels=SimpleNamespace(
            invalidate_jiten_live_state=lambda word, reading: forgotten.append((word, reading))
        )
    )
    answer = service.media.handle(
        "POST",
        "/api/v2/media/study/direct",
        {},
        lambda: {
            "grades": [
                {
                    "provider": "jiten",
                    "wordId": 7,
                    "readingIndex": 1,
                    "grade": "good",
                    "outcome": "confirmed",
                },
                {
                    "provider": "jpdb",
                    "wordId": 1234,
                    "readingIndex": 5,
                    "grade": "okay",
                    "outcome": "unknown",
                },
                {"provider": "other", "wordId": 1, "readingIndex": 0},
                {"provider": "jiten", "wordId": "x"},
                "junk",
            ]
        },
    )
    assert answer == {"ok": True, "accepted": 2}
    assert forgotten == [(7, 1)]  # jpdb keeps no cached state on the Mac


def test_the_mac_reads_jpdb_words_with_one_lookup():
    from pudge.light_novels import LightNovelService

    reader = LightNovelService.__new__(LightNovelService)
    asked = []
    row = [1234, 5, 77, "猫", "ねこ", 300, ["cat", ["feline", "puss"]], ["learning"], 1, None, ["n"]]

    def request(action, payload):
        asked.append((action, payload))
        return {"vocabulary_info": [row, None, [9, 9, 0, "犬", "いぬ", None, [], None, None, None, []]]}

    reader._jpdb_request = request
    cards = reader.jpdb_words([(1234, 5), (55, 0), (8, 1), (1234, 5), ("x", 1)])
    assert asked[0][0] == "lookup-vocabulary" and asked[0][1]["list"] == [[1234, 5], [55, 0], [8, 1]]
    assert cards[0]["spelling"] == "猫" and cards[0]["meanings"] == ["cat", "feline; puss"]
    assert cards[0]["normalizedState"] == "young" and cards[0]["dictionary_complete"] is True
    # Unknown to jpdb, or another word than asked: no meanings, never another word's.
    assert cards[1] == {"wordId": 55, "readingIndex": 0, "dictionary_complete": True, "not_found": True}
    assert cards[2]["not_found"] is True
    assert reader.jpdb_words([]) == []


def _flat(path: str, start: str, end: str | None = None) -> str:
    text = source(path)
    at = text.index(start)
    return re.sub(r"\s+", " ", text[at : text.index(end, at)] if end else text[at:])


def test_the_phone_asks_the_provider_itself_only_without_the_mac():
    media = _flat(
        "ios/Pudge/Features/Media/MediaModel.swift",
        "func word(_ token: StudyToken",
        "/// Add or review through the Mac.",
    )
    assert (
        "if app.macOffline, let direct = directClient() { return try await directWord(token, surface: surface, direct) }"
        in media
    )
    assert (
        "if let direct = directClient() { return try await directWord(token, surface: surface, direct) }"
        in media
    )
    assert "try? KeychainStore.load(provider.keychainKey, as: String.self)" in media
    assert 'client.media("study/direct", post: Request(grades: batch), as: Answer.self)' in media
    assert "case .confirmed, .unknown: logDirectGrade(" in media
    study = _flat("ios/Pudge/Features/Media/MediaModel.swift", "func study(_ action: String", "let request")
    assert 'if app.macOffline, action == "review", let grade, let direct = directClient() {' in study
    assert 'if action == "add" { return await addToDeck(add) }' in study
    positions = _flat(
        "ios/Pudge/Features/Media/MediaModel.swift", "func sendReadingPositions()", "let records"
    )
    assert "await sendDirectGrades(client)" in positions
    card = _flat("ios/Pudge/UI/StudyViews.swift", "struct WordDetailView: View {", "struct WordSheet: View {")
    assert "if !online && direct {" in card and "ForEach(media.directGradeChoices)" in card
    assert "if media.app.macOffline && !direct { showSaved(); return }" in card
    settings = _flat("ios/Pudge/UI/SettingsScreen.swift", "Section {", 'Section("Diagnostics")')
    assert "DirectKeyRow(media: model.media, provider: .jiten)" in settings
    assert "DirectKeyRow(media: model.media, provider: .jpdb)" in settings
    core = _flat("ios/PudgeCore/Sources/PudgeCore/DirectStudy.swift", "public enum DirectStudy {")
    assert (
        'request.setValue(provider == .jiten ? "ApiKey \\(key)" : "Bearer \\(key)", forHTTPHeaderField: "Authorization")'
        in core
    )
