import XCTest
@testable import PudgeCore

/// Following the audio keeps the spoken text between 10 % and 90 % of the screen.
final class ReadFollowTests: XCTestCase {
    func testAPausedAudiobookIsFollowedOnlyWhenHeardLast() {
        XCTAssertTrue(ReadFollow.opensAtAudio(playing: true, heardAt: 100, readAt: 900))
        XCTAssertTrue(ReadFollow.opensAtAudio(playing: false, heardAt: 500, readAt: nil))
        XCTAssertTrue(ReadFollow.opensAtAudio(playing: false, heardAt: 500, readAt: 400))   // listened on since
        XCTAssertFalse(ReadFollow.opensAtAudio(playing: false, heardAt: 500, readAt: 900))  // read on by eye
        XCTAssertFalse(ReadFollow.opensAtAudio(playing: false, heardAt: nil, readAt: 900))
    }

    func testTheSpokenPartStandsAsHighAsInItsParagraphWithinTheMiddleEightyPercent() {
        XCTAssertEqual(ReadFollow.anchor(start: 0, end: 10, length: 10), 0.5, accuracy: 0.001)    // the whole paragraph
        XCTAssertEqual(ReadFollow.anchor(start: 40, end: 60, length: 100), 0.5, accuracy: 0.001)
        XCTAssertEqual(ReadFollow.anchor(start: 0, end: 2, length: 100), 0.1, accuracy: 0.001)    // not the very top
        XCTAssertEqual(ReadFollow.anchor(start: 98, end: 100, length: 100), 0.9, accuracy: 0.001) // not the very bottom
        XCTAssertEqual(ReadFollow.anchor(start: 60, end: 80, length: 100), 0.7, accuracy: 0.001)
        XCTAssertEqual(ReadFollow.anchor(start: 5, end: 5, length: 0), 0.5, accuracy: 0.001)
        XCTAssertEqual(ReadFollow.anchor(start: 120, end: 90, length: 100), 0.9, accuracy: 0.001) // out of range: clamped
    }

    func testAChapterParagraphAnchorsOnItsSpokenSentence() throws {
        let chapter = try JSONDecoder().decode(ReadAlongChapter.self, from: Data(#"{"index":0,"title":"","startMs":0,"endMs":9000,"sentences":[{"p":0,"text":"一二三四五六七八九十","start":0,"end":10},{"p":0,"text":"一二三四五六七八九十","start":10,"end":20},{"p":0,"text":"一二三四五六七八九十","start":20,"end":30},{"p":0,"text":"一二三四五六七八九十","start":30,"end":40}],"anchors":[[0,0],[9000,40]]}"#.utf8))
        XCTAssertEqual(chapter.followAnchor(paragraph: 0..<4, current: 0), 0.125, accuracy: 0.001)
        XCTAssertEqual(chapter.followAnchor(paragraph: 0..<4, current: 2), 0.625, accuracy: 0.001)
        XCTAssertEqual(chapter.followAnchor(paragraph: 0..<4, current: 3), 0.875, accuracy: 0.001)
        XCTAssertEqual(chapter.followAnchor(paragraph: 0..<1, current: 0), 0.5, accuracy: 0.001)
    }
}
