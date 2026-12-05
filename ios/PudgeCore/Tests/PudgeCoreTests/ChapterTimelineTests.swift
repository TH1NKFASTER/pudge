import XCTest
@testable import PudgeCore

/// The audiobook player's timeline marks the current chapter and says what is left of it.
final class ChapterTimelineTests: XCTestCase {
    private let chapters = [AudioChapter(title: "001", startMs: 0, endMs: 600_000),
                            AudioChapter(title: "002", startMs: 600_000, endMs: 1_500_000),
                            AudioChapter(title: "003", startMs: 1_500_000, endMs: 2_000_000)]

    func testTheCurrentChaptersStartAndEndAreMarkedOnTheBook() throws {
        let marks = try XCTUnwrap(ChapterTimeline.marks(positionMs: 700_000, durationMs: 2_000_000, chapters: chapters))
        XCTAssertEqual(marks.start, 0.3, accuracy: 0.0001)
        XCTAssertEqual(marks.end, 0.75, accuracy: 0.0001)
        let first = try XCTUnwrap(ChapterTimeline.marks(positionMs: 0, durationMs: 2_000_000, chapters: chapters))
        XCTAssertEqual(first, ChapterTimeline.Marks(start: 0, end: 0.3))
        // One chapter (or none): nothing to mark.
        XCTAssertNil(ChapterTimeline.marks(positionMs: 10, durationMs: 600_000, chapters: [chapters[0]]))
        XCTAssertNil(ChapterTimeline.marks(positionMs: 10, durationMs: 600_000, chapters: []))
        XCTAssertNil(ChapterTimeline.marks(positionMs: 10, durationMs: 0, chapters: chapters))
    }

    func testTheChapterLineSaysWhatIsLeftOfTheChapter() {
        XCTAssertEqual(ChapterTimeline.chapterLine(positionMs: 700_000, durationMs: 2_000_000, chapters: chapters), "002 · 13:20 left")
        XCTAssertEqual(ChapterTimeline.chapterLine(positionMs: 1_999_000, durationMs: 2_000_000, chapters: chapters), "003 · 0:01 left")
        let untitled = [AudioChapter(title: "", startMs: 0, endMs: 3_600_000), AudioChapter(title: "", startMs: 3_600_000, endMs: 7_300_000)]
        XCTAssertEqual(ChapterTimeline.chapterLine(positionMs: 3_600_000, durationMs: 7_300_000, chapters: untitled), "1:01:40 left")
        XCTAssertNil(ChapterTimeline.chapterLine(positionMs: 10, durationMs: 600_000, chapters: [chapters[0]]))
    }

    func testTheThumbAndTheMarksShareOneTrack() {
        XCTAssertEqual(ChapterTimeline.x(fraction: 0, width: 300, thumb: 24), 12)
        XCTAssertEqual(ChapterTimeline.x(fraction: 1, width: 300, thumb: 24), 288)
        XCTAssertEqual(ChapterTimeline.x(fraction: 0.5, width: 300, thumb: 24), 150)
        XCTAssertEqual(ChapterTimeline.x(fraction: 2, width: 300, thumb: 24), 288)
        XCTAssertEqual(ChapterTimeline.position(x: 150, width: 300, thumb: 24, durationMs: 1_000_000), 500_000)
        XCTAssertEqual(ChapterTimeline.position(x: -40, width: 300, thumb: 24, durationMs: 1_000_000), 0)
        XCTAssertEqual(ChapterTimeline.position(x: 400, width: 300, thumb: 24, durationMs: 1_000_000), 1_000_000)
        XCTAssertEqual(ChapterTimeline.position(x: 100, width: 20, thumb: 24, durationMs: 1_000_000), 0)
    }
}
