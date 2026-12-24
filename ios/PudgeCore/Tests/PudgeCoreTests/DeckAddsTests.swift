import XCTest
@testable import PudgeCore

/// Words added to a deck from the iPhone: the colour of a new word already in a deck, and the
/// queue of adds that wait for a connection. Invented words.
final class DeckAddsTests: XCTestCase {
    private let known = StudyToken.deckKnownFlag, member = StudyToken.inDeckFlag

    private func token(_ state: String, flags: Int, id: Int = 7) -> StudyToken {
        let index = ReaderLook.wordStates.firstIndex(of: state)! + 1
        return StudyToken(start: 0, end: 1, wordId: id, readingIndex: 0, state: DirectStudy.code(state), flags: 3 | (1 << 3) | (index << 7) | flags)
    }

    func testANewWordInADeckHasItsOwnColour() throws {
        let inside = token("new", flags: known | member), outside = token("not_in_deck", flags: known), unknown = token("new", flags: 0)
        XCTAssertEqual([inside.inDeck, outside.inDeck, unknown.inDeck], [true, false, nil])
        let marks = WordMarks(inDeck: "#a78bfa")
        XCTAssertEqual([inside, outside, unknown].map { marks.color(for: $0) }, ["#a78bfa", nil, nil])
        // A word being learned keeps its state's colour, and the setting can be off.
        XCTAssertNil(marks.color(for: StudyToken(start: 0, end: 1, wordId: 7, readingIndex: 0, state: 1,
                                                 flags: 3 | (2 << 3) | (3 << 7) | known | member)))
        XCTAssertNil(WordMarks().color(for: inside))
        XCTAssertNil(DeckWordColor.current(enabled: false, saved: "#123456"))
        XCTAssertEqual(DeckWordColor.current(enabled: true, saved: "#ABCDEF"), "#abcdef")
        XCTAssertEqual(DeckWordColor.current(enabled: true, saved: nil), DeckWordColor.standard)
        XCTAssertEqual(DeckWordColor.valid("#12345g"), DeckWordColor.standard)
        // The state colours stay apart from it.
        XCTAssertFalse(ReaderLook.defaultColors.values.contains(DeckWordColor.standard))
    }

    func testAnAddedWordsRowSaysItIsInADeck() {
        let row = token("not_in_deck", flags: known).rowInDeck
        let now = StudyToken(start: 0, end: 1, wordId: 7, readingIndex: 0, state: row.state, flags: row.flags)
        XCTAssertTrue(now.isNewInDeck)
        XCTAssertTrue(now.wantsMark && now.wantsFurigana)
        // A word learned outside the decks stays what it was.
        XCTAssertEqual(StudyToken(start: 0, end: 1, wordId: 7, readingIndex: 0, state: 3, flags: token("mature", flags: known).rowInDeck.flags).wordState, "mature")
    }

    private func add(_ id: String, word: Int = 7, deck: String = "12", uncertain: Bool = false) -> PendingDeckAdd {
        PendingDeckAdd(id: id, provider: "jiten", token: token("not_in_deck", flags: known, id: word), surface: "猫", deckId: deck, sentence: "猫だ。",
                       clip: DeckClip(episodeId: 3, startMs: 1000, endMs: 2000, atMs: 1500), at: 100, uncertain: uncertain)
    }

    func testOneWordWaitsOnceAndSurvivesARelaunch() throws {
        var queue = DeckAddQueue()
        queue.wait(add("a", uncertain: true))
        queue.wait(add("b", word: 8))
        // The same word again, for another deck: the later tap counts, what may have arrived stays so.
        queue.wait(add("c", deck: "13"))
        XCTAssertEqual(queue.adds.map(\.id), ["b", "c"])
        XCTAssertEqual(queue.waiting("7:0")?.deckId, "13")
        XCTAssertEqual(queue.waiting("7:0")?.uncertain, true)
        queue.mark("c", uncertain: false)
        XCTAssertEqual(queue.waiting("7:0")?.uncertain, false)
        XCTAssertEqual(DeckAddQueue.load(try JSONEncoder().encode(queue)), queue)
        XCTAssertTrue(DeckAddQueue.load(nil).isEmpty && DeckAddQueue.load(Data("x".utf8)).isEmpty)
        queue.settled("b"); queue.settled("c")
        XCTAssertTrue(queue.isEmpty)
        // Its state from before comes back when it is cancelled.
        XCTAssertEqual(add("a").token.row, token("not_in_deck", flags: known).row)
    }

    func testClipsWaitForTheMacTwoWeeksAtMost() {
        var queue = DeckAddQueue()
        queue.waitClip(add("a"), at: 0)
        queue.waitClip(add("b"), at: 50)  // the same word: one clip
        XCTAssertEqual(queue.clips.count, 1)
        queue.prune(now: 50 + DeckAddQueue.clipSeconds)
        XCTAssertEqual(queue.clips.count, 1)
        queue.prune(now: 51 + DeckAddQueue.clipSeconds)
        XCTAssertTrue(queue.isEmpty)
        queue.waitClip(add("a"), at: 0)
        queue.settledClip(queue.clips[0])
        XCTAssertTrue(queue.isEmpty)
        XCTAssertEqual([1, 2, 3, 9].map { DeckAddQueue.retryDelay(attempt: $0) }, [30, 120, 600, 600])
    }
}
