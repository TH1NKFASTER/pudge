import XCTest
@testable import PudgeCore

/// Reading without the Mac: the cards of downloaded volumes, and volumes finished here.
final class ReadingPlacesTests: XCTestCase {
    private func novel() throws -> LightNovelItem {
        let json = """
        {"id": 5, "title": "Volume", "volume": 1, "chapters": 3, "chapter": 0, "offset": 0, "finished": false,
         "hasCover": false, "hasAudio": false, "updatedAt": 100, "progress": 0}
        """
        return try JSONDecoder().decode(LightNovelItem.self, from: Data(json.utf8))
    }
    private func manga(read: Int = 4) throws -> MangaItem {
        let json = """
        {"id": 7, "title": "Volume", "pages": 20, "position": 3, "readPages": \(read), "rightToLeft": true, "ocrPages": 0, "updatedAt": 100}
        """
        return try JSONDecoder().decode(MangaItem.self, from: Data(json.utf8))
    }
    private let chapters = [LightNovelChapterInfo](
        [(0, 100), (1, 300), (2, 600)].map { row in
            try! JSONDecoder().decode(LightNovelChapterInfo.self, from: Data("{\"index\": \(row.0), \"title\": \"\", \"characters\": \(row.1)}".utf8))
        })

    func testANovelCardShowsThePlaceReadHere() throws {
        let read = try novel().read(chapter: 2, offset: 0.5, at: 900, chapters: chapters)
        XCTAssertEqual(read.progress ?? 0, 0.7, accuracy: 0.0001)
        XCTAssertEqual(read.chapter, 2); XCTAssertEqual(read.offset, 0.5)
        XCTAssertEqual(read.updatedAt, 900)
        // An older time never moves it back; without the chapters' sizes the known progress stays.
        XCTAssertEqual(try novel().read(chapter: 1, offset: 0, at: 50, chapters: []).updatedAt, 100)
        XCTAssertEqual(try novel().read(chapter: 1, offset: 0, at: nil, chapters: []).progress, 0)
        XCTAssertEqual(LightNovelItem.progress(chapter: 2, offset: 7, chapters: chapters), 1)
        XCTAssertEqual(LightNovelItem.progress(chapter: 0, offset: -1, chapters: chapters), 0)
    }

    func testAMangaCardShowsThePagesReadHere() throws {
        let read = try manga().read(page: 10, through: 11, at: 900)
        XCTAssertEqual(read.position, 10); XCTAssertEqual(read.readPages, 12); XCTAssertEqual(read.updatedAt, 900)
        XCTAssertEqual(try manga().read(page: 19, through: 20, at: 900).readPages, 20)
        // Turned back: what was read stays read.
        XCTAssertEqual(try manga(read: 15).read(page: 2, through: nil, at: 900).readPages, 15)
        // Never opened here (the Mac's page 0): not "one page read".
        XCTAssertEqual(try manga(read: 0).read(page: 0, through: nil, at: nil).readPages, 0)
    }

    func testFinishedVolumesWaitForTheirMac() throws {
        var finishes = NovelFinishes()
        let first = PendingNovelFinish(book: 5, chapter: 2, offset: 1, at: 10, serverId: "a")
        finishes.wait(first)
        finishes.wait(PendingNovelFinish(book: 5, chapter: 2, offset: 1, at: 20, serverId: "a"))
        finishes.wait(PendingNovelFinish(book: 5, chapter: 0, offset: 0, at: 30, serverId: "b"))
        XCTAssertEqual(finishes.items.map(\.at), [20, 30])
        XCTAssertEqual(finishes.books(of: "a"), [5])
        XCTAssertTrue(finishes.waits(5, serverId: "b")); XCTAssertFalse(finishes.waits(6, serverId: "a"))
        // Finished again meanwhile: the newer one still waits.
        finishes.settled(first)
        XCTAssertEqual(finishes.items.count, 2)
        let kept = NovelFinishes.load(try JSONEncoder().encode(finishes))
        XCTAssertEqual(kept, finishes)
        for item in kept.items { finishes.settled(item) }
        XCTAssertTrue(finishes.items.isEmpty)
        XCTAssertEqual(NovelFinishes.load(nil), NovelFinishes()); XCTAssertEqual(NovelFinishes.load(Data("x".utf8)), NovelFinishes())
        XCTAssertTrue(try novel().markedFinished().finished)
    }
}
