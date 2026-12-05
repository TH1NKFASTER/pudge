"""A card's state fits on its card, on the Mac and on the iPhone; a phone download says
when the Mac is preparing the copy.

Most anime cards cut their state short ("Waiting for Japanese speech verif…"): the Mac
showed it on one 9 px line and the phone on one 10 pt line. Both now give it up to two
lines (the Mac's cards 76 px of text, 80 px with a download line; the phone's 88 pt), and
the longest state is shorter ("Not aligned: timing may be off"). On the phone an episode
download showed "Downloading: N%" twice: first while the Mac prepared the copy, then while
it came. The card and the row now say "Preparing on the Mac: N%" first.
"""

from __future__ import annotations

from css_support import css_rules
from source_policy import source

from pudge import i18n


def test_the_macs_card_states_take_two_lines() -> None:
    rules = css_rules("index.html")
    for selector in (".airing-meta .airing-state", ".airing-meta .download-card-state"):
        assert rules.get(selector, "-webkit-line-clamp") == "2", selector
        assert rules.get(selector, "white-space") == "normal", selector
        assert rules.get(selector, "display") == "-webkit-box", selector
    assert rules.get(".airing-meta", "height") == "76px" and rules.get(".airing-meta", "min-height") == "76px"
    assert rules.get(".download-available-card .airing-meta", "height") == "80px"


def test_the_longest_states_are_shorter() -> None:
    assert i18n.catalog("en")["home.couldnTSyncRawSubtitles"] == "Not aligned: timing may be off"
    assert i18n.catalog("ru")["home.couldnTSyncRawSubtitles"] == "Не выровнены: тайминг может съехать"
    for lang in ("en", "ru"):
        catalog = i18n.catalog(lang)
        for key in (
            "home.couldnTSyncRawSubtitles",
            "home.waitingForJapaneseSpeechVerification",
            "release.queuedTorrentsOff",
            "label.waitingTextSubs",
        ):
            assert len(catalog[key]) <= 40, (lang, key, catalog[key])  # two lines of a 124 px card


CORE = "ios/PudgeCore/Sources/PudgeCore/LibraryCards.swift"
MEDIA = "ios/Pudge/Features/Media/MediaModel.swift"
WATCH = "ios/Pudge/UI/WatchScreen.swift"
GRID = "ios/Pudge/UI/LibraryGrid.swift"
CORE_TESTS = "ios/PudgeCore/Tests/PudgeCoreTests/LibraryCardsTests.swift"


def test_the_phones_cards_take_two_lines_and_name_the_macs_preparation() -> None:
    core = source(CORE)
    assert "detail: String? = nil, lines: Int = 2)" in core
    assert 'case JobPhase.preparing: return "Preparing on the Mac: \\(percent(fraction))%"' in core
    assert core.count("MacCardText.job(phase: phase, fraction: fraction)") == 3  # anime, light novel, manga
    assert "case .running(_, let fraction)" not in core  # no job loses its phase on a card
    media = source(MEDIA)
    assert '"Preparing on the Mac…"' not in media and '"Downloading…"' not in media
    assert media.count("VideoJob(phase: JobPhase.preparing") == 5
    watch = source(WATCH)
    assert (
        watch.count(
            'Text("Ep \\(item.number): " + MacCardText.job(phase: job.phase, fraction: job.fraction))'
        )
        == 2
    )
    assert ".frame(width: width, height: 88)" in source(GRID)
    tests = source(CORE_TESTS)
    assert 'CardStatus("Preparing on the Mac: 90%", .accent, progress: 0.9)' in tests
