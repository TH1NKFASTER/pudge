import XCTest
@testable import PudgeCore

/// Downloads that go on while Pudge is not in front (BackgroundCarry, DownloadLedger).
final class BackgroundCarryTests: XCTestCase {
    private var folder: URL!
    private var partial: URL { folder.appendingPathComponent("video/12.part") }

    override func setUpWithError() throws {
        folder = FileManager.default.temporaryDirectory.appendingPathComponent("carry-" + UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder.appendingPathComponent("video"), withIntermediateDirectories: true)
    }
    override func tearDown() { try? FileManager.default.removeItem(at: folder) }

    private func bytes(_ count: Int) -> Data { Data((0..<count).map { UInt8(truncatingIfNeeded: $0 &* 31 &+ $0 / 251) }) }
    private func brought(_ data: Data) throws -> URL {
        let url = folder.appendingPathComponent("CFNetworkDownload_\(UUID().uuidString).tmp")
        try data.write(to: url); return url
    }

    func testTheRestIsTakenIntoThePartialFile() throws {
        let content = bytes(300_000), offset = 100_123
        try content.prefix(offset).write(to: partial)
        let rest = CarriedRest(file: "video/12.part", sha256: "ab", sizeBytes: 300_000, offset: Int64(offset))
        let location = try brought(content.suffix(from: offset))
        try BackgroundCarry.keep(location, rest, for: partial)
        XCTAssertFalse(FileManager.default.fileExists(atPath: location.path))
        XCTAssertEqual(BackgroundCarry.kept(for: partial), rest)
        var reported: [Int64] = []
        try BackgroundCarry.takeIn(rest, for: partial, chunk: 64 << 10) { reported.append($0) }
        XCTAssertEqual(try Data(contentsOf: partial), content)
        XCTAssertEqual(reported.last, 300_000)
        XCTAssertEqual(reported, reported.sorted())
        XCTAssertNil(BackgroundCarry.kept(for: partial))
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: partial.deletingLastPathComponent().path), ["12.part"])
    }

    func testARestTakenInHalfwayGoesOnWhereItWas() throws {
        let content = bytes(200_000)
        let rest = CarriedRest(file: "video/12.part", sha256: "ab", sizeBytes: 200_000, offset: 50_000)
        try BackgroundCarry.keep(try brought(content.suffix(from: 50_000)), rest, for: partial)
        // Pudge was ended after 70 000 more bytes were written.
        try content.prefix(120_000).write(to: partial)
        let expected = PartialDownload(sha256: "ab", sizeBytes: 200_000)
        XCTAssertTrue(BackgroundCarry.fits(rest, expected: expected, partialBytes: 120_000, restBytes: 150_000))
        try BackgroundCarry.takeIn(rest, for: partial, chunk: 32 << 10)
        XCTAssertEqual(try Data(contentsOf: partial), content)
    }

    func testAFileIOSBroughtWholeIsTheFile() throws {
        let content = bytes(90_000)
        let rest = CarriedRest(file: "video/12.part", sha256: "ab", sizeBytes: 90_000, offset: 0)
        try Data("old".utf8).write(to: partial)
        try BackgroundCarry.keep(try brought(content), rest, for: partial)
        try BackgroundCarry.takeIn(rest, for: partial)
        XCTAssertEqual(try Data(contentsOf: partial), content)
        XCTAssertNil(BackgroundCarry.kept(for: partial))
    }

    func testOnlyTheSameFilesRestFits() {
        let rest = CarriedRest(file: "video/12.part", sha256: "ab", sizeBytes: 1000, offset: 400)
        let same = PartialDownload(sha256: "ab", sizeBytes: 1000)
        XCTAssertTrue(BackgroundCarry.fits(rest, expected: same, partialBytes: 400, restBytes: 600))
        XCTAssertFalse(BackgroundCarry.fits(rest, expected: same, partialBytes: 399, restBytes: 600), "a gap")
        XCTAssertFalse(BackgroundCarry.fits(rest, expected: same, partialBytes: 400, restBytes: 599), "cut off")
        XCTAssertFalse(BackgroundCarry.fits(rest, expected: PartialDownload(sha256: "cd", sizeBytes: 1000), partialBytes: 400, restBytes: 600))
        XCTAssertFalse(BackgroundCarry.fits(rest, expected: PartialDownload(sha256: "ab", sizeBytes: 1001), partialBytes: 400, restBytes: 600))
        XCTAssertFalse(BackgroundCarry.fits(rest, expected: same, partialBytes: 1001, restBytes: 600))
    }

    func testARestWithoutItsMarkerOrFileIsNone() throws {
        XCTAssertNil(BackgroundCarry.kept(for: partial))
        try Data([1]).write(to: BackgroundCarry.restURL(for: partial))
        XCTAssertNil(BackgroundCarry.kept(for: partial))
        BackgroundCarry.discard(for: partial)
        XCTAssertFalse(FileManager.default.fileExists(atPath: BackgroundCarry.restURL(for: partial).path))
        // A file that is gone already: no marker is left behind either.
        let rest = CarriedRest(file: "video/12.part", sha256: "ab", sizeBytes: 10, offset: 0)
        XCTAssertThrowsError(try BackgroundCarry.keep(folder.appendingPathComponent("gone"), rest, for: partial))
        XCTAssertFalse(FileManager.default.fileExists(atPath: BackgroundCarry.markerURL(for: partial).path))
    }

    func testTheTaskSaysWhichRestItCarries() {
        let rest = CarriedRest(file: "reading/ln-3.part", sha256: "ab", sizeBytes: 1000, offset: 400)
        XCTAssertEqual(CarriedRest(text: rest.text), rest)
        XCTAssertNil(CarriedRest(text: nil))
        XCTAssertNil(CarriedRest(text: "12"))
    }

    /// The queue is handed over before the Mac has prepared its episodes: the answer names the edition.
    func testAnEpisodeAskedForEarlyGetsItsEditionFromTheAnswer() throws {
        let sha = String(repeating: "0a", count: 32)
        let early = CarriedRest(file: "video/12.part", sha256: "", sizeBytes: 0, offset: 0)
        XCTAssertFalse(early.known)
        XCTAssertEqual(early.brought(etag: "\"\(sha)\"", bytes: 900), CarriedRest(file: "video/12.part", sha256: sha, sizeBytes: 900, offset: 0))
        for etag in [nil, "", "\"abc\"", "\"" + String(repeating: "zz", count: 32) + "\""] as [String?] {
            XCTAssertNil(early.brought(etag: etag, bytes: 900), etag ?? "no ETag")
        }
        XCTAssertNil(early.brought(etag: "\"\(sha)\"", bytes: 0))
        // The rest of a part here: its edition is known, all of it has to come.
        let rest = CarriedRest(file: "video/12.part", sha256: sha, sizeBytes: 1000, offset: 400)
        XCTAssertEqual(rest.brought(etag: "\"\(sha)-400\"", bytes: 600), rest)
        XCTAssertNil(rest.brought(etag: "\"\(sha)-400\"", bytes: 599))
        XCTAssertEqual(BackgroundCarry.edition(etag: "\"\(sha)-400\""), sha)
    }

    func testADownloadIOSBeganServesTheOneWantedNow() {
        let wanted = CarriedRest(file: "video/12.part", sha256: "ab", sizeBytes: 1000, offset: 400)
        XCTAssertTrue(wanted.serves(wanted))
        XCTAssertTrue(CarriedRest(file: "video/12.part", sha256: "ab", sizeBytes: 1000, offset: 0).serves(wanted))
        XCTAssertTrue(CarriedRest(file: "video/12.part", sha256: "", sizeBytes: 0, offset: 0).serves(wanted), "begun before the Mac had the copy")
        XCTAssertFalse(CarriedRest(file: "video/12.part", sha256: "ab", sizeBytes: 1000, offset: 401).serves(wanted), "a gap")
        XCTAssertFalse(CarriedRest(file: "video/12.part", sha256: "cd", sizeBytes: 1000, offset: 0).serves(wanted))
        XCTAssertFalse(CarriedRest(file: "video/13.part", sha256: "ab", sizeBytes: 1000, offset: 0).serves(wanted))
    }

    func testAnEpisodeIsAskedForBeforeItIsPrepared() {
        let route = "/api/v2/media/episodes/12/content?quality=original&place=3"
        XCTAssertEqual(BackgroundCarry.episodeRoute(12, quality: "original", place: 3, CarriedRest(file: "", sha256: "", sizeBytes: 0, offset: 0)), route)
        XCTAssertEqual(BackgroundCarry.episodeRoute(12, quality: "original", place: 3, CarriedRest(file: "", sha256: "ab", sizeBytes: 1000, offset: 400)),
                       route + "&sha256=ab&from=400")
    }

    func testTheRestIsAskedForAsAFileOfItsOwn() {
        let route = "/api/v2/resources/r/content?sha256=ab"
        XCTAssertEqual(BackgroundCarry.route(route, from: 0), route)
        XCTAssertEqual(BackgroundCarry.route(route, from: 4096), route + "&from=4096")
    }

    func testWhereADownloadGoesOn() {
        XCTAssertFalse(BackgroundCarry.carries(inFront: true, keptRunning: false))
        XCTAssertTrue(BackgroundCarry.carries(inFront: false, keptRunning: false))
        XCTAssertFalse(BackgroundCarry.carries(inFront: false, keptRunning: true), "iOS keeps Pudge running")
        XCTAssertFalse(BackgroundCarry.takesBack(received: 0, quietFor: 3))
        XCTAssertTrue(BackgroundCarry.takesBack(received: 0, quietFor: 6), "iOS has not begun")
        XCTAssertFalse(BackgroundCarry.takesBack(received: 5_000_000, quietFor: 30))
        XCTAssertTrue(BackgroundCarry.takesBack(received: 5_000_000, quietFor: 60))
    }

    func testAMomentAwayChangesNothing() {
        // Control Center over the app: what iOS got in those seconds is less than the wait for it.
        XCTAssertTrue(BackgroundCarry.takesBack(away: 3, watched: false))
        XCTAssertFalse(BackgroundCarry.takesBack(away: 30, watched: false))
        XCTAssertTrue(BackgroundCarry.takesBack(away: 30, watched: true), "it plays from the bytes here")
        XCTAssertFalse(BackgroundCarry.takesBack(away: 600, watched: true))
    }

    func testEveryFileOfACutDownloadNamesItsPartialFile() {
        let folder = URL(fileURLWithPath: "/store/video", isDirectory: true)
        for name in ["12.part", "12.part.json", "12.part.rest", "12.part.rest.json"] {
            XCTAssertEqual(BackgroundCarry.partial(of: folder.appendingPathComponent(name))?.path, "/store/video/12.part", name)
        }
        for name in ["12.json", "12.mp4", "12.cues.json", "12.rest", "part"] {
            XCTAssertNil(BackgroundCarry.partial(of: folder.appendingPathComponent(name)), name)
        }
        let partial = folder.appendingPathComponent("12.part")
        XCTAssertEqual(BackgroundCarry.partial(of: BackgroundCarry.restURL(for: partial))?.path, partial.path)
        XCTAssertEqual(BackgroundCarry.partial(of: BackgroundCarry.markerURL(for: partial))?.path, partial.path)
        XCTAssertEqual(BackgroundCarry.partial(of: RangedResume.markerURL(for: partial))?.path, partial.path)
    }

    /// An episode of 2 GB came to a device with 2 GB free: both files at once would not fit.
    func testTheRestGivesItsSpaceBackWhileItIsTakenIn() throws {
        #if canImport(Darwin)
        let size = 24 << 20, offset = 1 << 20
        let content = (1...UInt8(size >> 20)).reduce(into: Data()) { $0.append(Data(repeating: $1, count: 1 << 20)) }
        try content.prefix(offset).write(to: partial)
        let rest = CarriedRest(file: "video/12.part", sha256: "ab", sizeBytes: Int64(size), offset: Int64(offset))
        try BackgroundCarry.keep(try brought(content.suffix(from: offset)), rest, for: partial)
        func allocated() -> Int {
            var info = stat()
            guard stat(BackgroundCarry.restURL(for: partial).path, &info) == 0 else { return -1 }
            return Int(info.st_blocks) * 512
        }
        let before = allocated()
        XCTAssertGreaterThanOrEqual(before, size - offset)
        var halfway: Int?
        try BackgroundCarry.takeIn(rest, for: partial, chunk: 2 << 20) { written in
            if halfway == nil, written >= Int64(size / 2) { halfway = allocated() }
        }
        XCTAssertLessThan(try XCTUnwrap(halfway), before * 3 / 5)
        XCTAssertEqual(try Data(contentsOf: partial), content)
        #endif
    }

    // MARK: The progress iOS shows

    func testOneDownload() {
        var ledger = DownloadLedger()
        XCTAssertTrue(ledger.idle)
        ledger.add(1, title: "Black Clover · 182", running: true)
        XCTAssertFalse(ledger.idle)
        XCTAssertEqual(ledger.total, 100_000)
        XCTAssertEqual(ledger.done(), 0)
        ledger.progress(1, 0.345)
        XCTAssertEqual(ledger.done(), 34_500)
        XCTAssertEqual(ledger.title, "Black Clover · 182")
        XCTAssertEqual(ledger.subtitle, "Downloading · 34 %")
        ledger.finish(1)
        XCTAssertTrue(ledger.idle)
        XCTAssertEqual(ledger.done(), 100_000)
        XCTAssertFalse(ledger.failed)
    }

    func testAQueueCountsAllOfItsEpisodes() {
        var ledger = DownloadLedger()
        for number in 1...3 { ledger.add(number, title: "Kingdom · \(number)") }
        ledger.add(1, title: "Kingdom · 1", running: true)
        ledger.progress(1, 0.5)
        XCTAssertEqual(ledger.total, 300_000)
        XCTAssertEqual(ledger.done(), 50_000)
        XCTAssertEqual(ledger.subtitle, "1 of 3 · 50 %")
        ledger.finish(1)
        XCTAssertEqual(ledger.title, "Kingdom · 2", "the next one waiting")
        ledger.progress(2, 0.25)
        XCTAssertEqual(ledger.subtitle, "2 of 3 · 25 %")
        XCTAssertEqual(ledger.done(), 125_000)
        ledger.finish(2, failed: true); ledger.leave(3); ledger.leave(1)
        XCTAssertTrue(ledger.idle); XCTAssertTrue(ledger.failed)
        XCTAssertEqual(ledger.done(), 200_000)
    }

    func testItNeverGoesBackAndIsNotFullBeforeTheEnd() {
        var ledger = DownloadLedger()
        ledger.add(1, title: "A", running: true)
        ledger.progress(1, 0.9)
        XCTAssertEqual(ledger.done(), 90_000)
        ledger.progress(1, 0)  // it starts over from 0
        XCTAssertEqual(ledger.done(), 90_000)
        ledger.progress(1, 1)
        XCTAssertEqual(ledger.done(), 99_999, "still to be checked")
        XCTAssertEqual(ledger.done(alive: true), 99_999)
        ledger.finish(1)
        XCTAssertEqual(ledger.done(), 100_000)
    }

    func testAPreparationOnTheMacMovesItToo() {
        var ledger = DownloadLedger()
        ledger.add(1, title: "A", running: true)
        XCTAssertEqual(ledger.done(alive: true), 1)
        XCTAssertEqual(ledger.done(alive: true), 2)
        XCTAssertEqual(ledger.done(), 2)
    }

    func testAskedForAgainItCountsAgain() {
        var ledger = DownloadLedger()
        ledger.add(1, title: "A", running: true); ledger.finish(1, failed: true)
        ledger.add(1, title: "A", running: true)
        XCTAssertFalse(ledger.idle); XCTAssertFalse(ledger.failed)
        ledger.progress(7, 0.5); ledger.finish(7); ledger.leave(7)  // unknown ones change nothing
        XCTAssertEqual(ledger.total, 100_000)
    }
}
