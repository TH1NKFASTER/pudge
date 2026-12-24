import Foundation
import XCTest
@testable import PudgeCore

/// New words picked out besides their state (WordMarks): those in a deck, the frequent ones in no
/// deck, and the only new word of a sentence, by the rules of the Jiten apps. Invented words.
final class WordMarksTests: XCTestCase {
    private let marks = WordMarks(inDeck: "#a78bfa", popular: "#fde047", popularRank: 30_000, single: "#359eff")

    /// One character for a word: "n" new in no deck, "d" new in a deck, "?" new (decks not known),
    /// "k" known, "." a full stop, " " no word. `ranks` by word id (its place in the alphabet of the test).
    private func token(_ kind: Character, at start: Int, id: Int, rank: Int) -> StudyToken {
        let state = kind == "k" ? "mature" : kind == "n" ? "not_in_deck" : "new"
        let known = StudyToken.deckKnownFlag, member = StudyToken.inDeckFlag
        let decks = kind == "n" ? known : kind == "d" || kind == "k" ? known | member : 0
        let jiten = kind == "k" ? 3 : 1
        let index = ReaderLook.wordStates.firstIndex(of: state)! + 1
        return StudyToken(start: start, end: start + 1, wordId: id, readingIndex: 0, state: kind == "k" ? 3 : 0,
                          flags: 3 | (jiten << 3) | (index << 7) | decks | (rank << StudyToken.rankShift))
    }
    private func paragraph(_ kinds: String, text: String? = nil, ids: [Int: Int] = [:], ranks: [Int: Int] = [:]) -> TextParagraph {
        var tokens: [StudyToken] = []
        for (at, kind) in kinds.enumerated() where kind != "." && kind != " " {
            tokens.append(token(kind, at: at, id: ids[at] ?? at + 1, rank: ranks[at] ?? 900))
        }
        return TextParagraph(text: text ?? kinds.replacingOccurrences(of: ".", with: "。"), tokens: tokens)
    }

    func testAPopularNewWordInNoDeckHasItsColour() {
        func color(_ kind: Character, _ rank: Int) -> String? { marks.color(for: token(kind, at: 0, id: 1, rank: rank)) }
        XCTAssertEqual(color("n", 30_000), "#fde047")
        XCTAssertNil(color("n", 30_001), "rarer than the limit")
        XCTAssertNil(color("n", 0), "no rank known")
        XCTAssertEqual(color("d", 100), "#a78bfa", "in a deck: nothing to add")
        XCTAssertNil(color("?", 100), "nobody said whether it is in a deck")
        XCTAssertNil(color("k", 100))
        XCTAssertNil(WordMarks(popular: nil).color(for: token("n", at: 0, id: 1, rank: 5)))
        // The card's badge: by what is known of the word there.
        XCTAssertEqual(marks.newColor(inDeck: false, rank: 5), "#fde047")
        XCTAssertEqual(marks.newColor(inDeck: true, rank: 0), "#a78bfa")
        XCTAssertNil(marks.newColor(inDeck: nil, rank: 5))
    }

    func testTheSubtitleThemeKeepsItsOutlineUnderTheColour() throws {
        let word = ##"{"text":"#ff0000","outline":"#000000","outlineSize":2}"##
        let json = ##"{"source":"x","theme":"x","fontFamily":"x","fontSize":40,"borderSize":2,"unparsed":\##(word),"states":[\##(word)]}"##
        let look = try JSONDecoder().decode(SubtitleLook.self, from: Data(json.utf8))
        XCTAssertEqual(look.style(token("n", at: 0, id: 1, rank: 7), marks: marks).text, "#fde047")
        XCTAssertEqual(look.style(token("n", at: 0, id: 1, rank: 7), marks: marks).outline, "#000000")
        XCTAssertEqual(look.style(token("n", at: 0, id: 1, rank: 40_000), marks: marks).text, "#ff0000")
        XCTAssertEqual(look.style(token("d", at: 0, id: 1, rank: 7), marks: marks).text, "#a78bfa")
    }

    func testTheOnlyNewWordOfASentenceGlows() {
        XCTAssertEqual(marks.onlyNewWords(in: paragraph("kknk")), [2])
        XCTAssertEqual(marks.onlyNewWords(in: paragraph("kkdk")), [2], "also one that is in a deck")
        XCTAssertEqual(marks.onlyNewWords(in: paragraph("kkkk")), [])
        XCTAssertEqual(marks.onlyNewWords(in: paragraph("knkn")), [], "two of them")
        XCTAssertEqual(marks.onlyNewWords(in: paragraph("knkn", ids: [1: 7, 3: 7])), [1, 3], "the same word twice")
        XCTAssertEqual(marks.onlyNewWords(in: paragraph("kn")), [], "too short to be a sentence")
        XCTAssertEqual(WordMarks(single: nil).onlyNewWords(in: paragraph("kknk")), [])
    }

    func testARareWordNeitherGlowsNorHidesTheOther() {
        XCTAssertEqual(marks.onlyNewWords(in: paragraph("kknk", ranks: [2: 15_001])), [])
        XCTAssertEqual(marks.onlyNewWords(in: paragraph("nknk", ranks: [0: 200_000, 2: 15_000])), [2], "a name")
        XCTAssertEqual(marks.onlyNewWords(in: paragraph("nknk", ranks: [0: 0])), [], "no rank known: it counts")
    }

    func testEachSentenceCountsOnItsOwn() {
        let text = paragraph("kknk.nkkk.nnkk.kn")
        XCTAssertEqual(marks.onlyNewWords(in: text), [2, 4], "indices of the tokens, not of the characters")
        XCTAssertEqual(marks.onlyNewWords(in: text, wholeText: true), [], "a subtitle line is one sentence")
        XCTAssertEqual(marks.onlyNewWords(in: paragraph("kk.nk"), wholeText: true), [2])
    }

    func testSentencesCoverTheWholeText() {
        for text in ["", "ねこ", "ねこ。いぬ", "「ねこ！」と言う。…　いぬ？！\nとり", "。。"] {
            let parts = TextUnits.sentences(text)
            XCTAssertEqual(parts.reduce(0) { $0 + $1.count }, text.utf16.count, text)
            XCTAssertEqual(parts.map(\.lowerBound).dropFirst().map { $0 }, parts.map(\.upperBound).dropLast().map { $0 }, text)
        }
        XCTAssertEqual(TextUnits.sentences("「ねこ！」と言う。いぬ"), [0..<5, 5..<9, 9..<11])
        XCTAssertEqual(TextUnits.sentence("「ねこ！」と言う。いぬ", at: 6), 5..<9)
    }

    func testAFresherStateKeepsTheRank() {
        let word = token("n", at: 0, id: 1, rank: 1_234)
        XCTAssertEqual(word.rank, 1_234)
        let row = StudyStateRow(wordId: 1, readingIndex: 0, state: 1, flags: 3 | (2 << 3))
        XCTAssertEqual([word].updating([row.key: row])[0].rank, 1_234, "the states of a grade carry none")
        let ranked = StudyStateRow(wordId: 1, readingIndex: 0, state: 1, flags: 3 | (2 << 3) | (99 << StudyToken.rankShift))
        let updated = [word].updating([row.key: ranked])[0]
        XCTAssertEqual(updated.rank, 99)
        XCTAssertEqual(updated.state, 1)
        // The highest rank there is room for does not touch the other flags.
        XCTAssertEqual(token("d", at: 0, id: 1, rank: StudyToken.rankMask).rank, StudyToken.rankMask)
        XCTAssertTrue(token("d", at: 0, id: 1, rank: StudyToken.rankMask).isNewInDeck)
    }

    func testTheSettingsAreOnUntilSwitchedOff() throws {
        let defaults = try XCTUnwrap(UserDefaults(suiteName: "word-marks-" + UUID().uuidString))
        XCTAssertEqual(WordMarks.current(defaults), WordMarks(inDeck: DeckWordColor.standard, popular: WordMarks.standardPopular, single: WordMarks.standardSingle))
        defaults.set(false, forKey: WordMarks.singleEnabledKey)
        defaults.set("#ABCDEF", forKey: WordMarks.popularColorKey)
        defaults.set(5_000, forKey: WordMarks.popularRankKey)
        defaults.set("no colour", forKey: DeckWordColor.colorKey)
        let set = WordMarks.current(defaults)
        XCTAssertNil(set.single)
        XCTAssertEqual(set.popular, "#abcdef"); XCTAssertEqual(set.popularRank, 5_000)
        XCTAssertEqual(set.inDeck, DeckWordColor.standard)
        XCTAssertTrue(WordMarks.ranks.contains(WordMarks.standardPopularRank) && WordMarks.ranks.contains(WordMarks.standardSingleRank))
        for color in [WordMarks.standardPopular, DeckWordColor.standard] {
            XCTAssertFalse(ReaderLook.defaultColors.values.contains(color))
        }
    }
}
