import XCTest
@testable import PudgeCore

/// The audiobook's chapter rows: listened ones filled, the current one filled as far as listened.
final class ChapterListeningTests: XCTestCase {
    private let chapters = [
        AudioChapter(title: "One", startMs: 0, endMs: 60_000),
        AudioChapter(title: "Two", startMs: 60_000, endMs: 180_000),
        AudioChapter(title: "Three", startMs: 180_000, endMs: 300_000),
    ]

    func testChaptersBeforeThePlaceAreListenedAndThePlacesChapterShowsItsShare() {
        let states = ChapterListening.states(chapters: chapters, positionMs: 90_000, durationMs: 300_000, finished: false)
        XCTAssertEqual(states, [.listened, .current(0.25), .ahead])
    }

    func testTheStartAndAFinishedBook() {
        XCTAssertEqual(ChapterListening.states(chapters: chapters, positionMs: 0, durationMs: 300_000, finished: false),
                       [.current(0), .ahead, .ahead])
        XCTAssertEqual(ChapterListening.states(chapters: chapters, positionMs: 10_000, durationMs: 300_000, finished: true),
                       [.listened, .listened, .listened])
        XCTAssertEqual(ChapterListening.states(chapters: chapters, positionMs: 300_000, durationMs: 300_000, finished: false),
                       [.listened, .listened, .listened])
    }

    func testChaptersWithoutAnEndRunToTheNextStart() {
        let open = [AudioChapter(title: "A", startMs: 0, endMs: 0), AudioChapter(title: "B", startMs: 100_000, endMs: 0)]
        XCTAssertEqual(ChapterListening.states(chapters: open, positionMs: 150_000, durationMs: 200_000, finished: false),
                       [.listened, .current(0.5)])
    }
}
