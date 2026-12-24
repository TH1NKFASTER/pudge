import XCTest
@testable import PudgeCore

/// Audiobooks to download that the Mac has not prepared yet.
final class WantedBooksTests: XCTestCase {
    func testAPreparedBookDownloadsOnce() {
        var wanted = WantedBooks()
        XCTAssertFalse(wanted.take("a"))  // prepared, but nobody asked for it
        wanted.ask("a"); wanted.ask("b"); wanted.ask("a")
        XCTAssertEqual(wanted.assets, ["a", "b"])
        // The answer to the request and a catalog both say it is ready: one download.
        XCTAssertTrue(wanted.take("a"))
        XCTAssertFalse(wanted.take("a"))
        XCTAssertEqual(wanted.assets, ["b"])
    }

    func testACancelledOneDoesNotDownload() {
        var wanted = WantedBooks(["a", "b"])
        wanted.forget("a")
        XCTAssertFalse(wanted.contains("a"))
        XCTAssertFalse(wanted.take("a"))
        XCTAssertTrue(wanted.contains("b"))
    }

    func testOnlyTheOnesGoneFromTheMacAreForgotten() {
        var wanted = WantedBooks(["a", "b", "c"])
        wanted.keep(listed: ["c", "x", "a"])
        XCTAssertEqual(wanted.assets, ["a", "c"])
        // Kept over launches as they are.
        XCTAssertEqual(WantedBooks(wanted.assets), wanted)
    }

    /// The Mac's file was touched: its book waits to be prepared again, and the copy here counts
    /// as an older edition. Prepared, it may be the same one.
    func testABookPreparedAgainIsNoOlderEdition() throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("wanted-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: folder) }
        func id() -> String { UUID().uuidString.lowercased() }
        let asset = id(), server = id()
        func edition() -> AudioManifest {
            AudioManifest(assetId: asset, editionId: id(), timelineRevision: "r1", title: "本", durationMs: 1000,
                          parts: [AudioPart(partId: id(), resourceId: id(), sha256: String(repeating: "a", count: 64), sizeBytes: 10,
                                            fileName: "a.m4a", offsetMs: 0, durationMs: 1000)], chapters: [])
        }
        let store = try LocalStore.open(at: folder), here = edition(), newer = edition()
        try store.saveManifest(here); try store.markRemote(here, serverId: server)
        try store.retireMissing(serverId: server, listed: [], pendingAssets: [asset])
        XCTAssertEqual(try store.retiredReasons(), [here.id: "edition"])
        // Another edition of it: the one here stays the older one.
        try store.saveManifest(newer); try store.markRemote(newer, serverId: server)
        XCTAssertEqual(try store.retiredReasons(), [here.id: "edition"])
        try store.markRemote(here, serverId: server)
        XCTAssertEqual(try store.retiredReasons(), [:])
    }
}
