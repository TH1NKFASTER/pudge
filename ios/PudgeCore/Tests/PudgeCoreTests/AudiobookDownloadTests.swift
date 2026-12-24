import XCTest
@testable import PudgeCore

/// Audiobook files that come past the router and with iOS in turn (AudioContinuation, TransferRecord).
final class AudiobookDownloadTests: XCTestCase {
    private func part(_ size: Int64 = 1000) -> AudioPart {
        AudioPart(partId: "p1", resourceId: "r1", sha256: String(repeating: "ab", count: 32), sizeBytes: size, fileName: "1.m4a", offsetMs: 0, durationMs: 60_000)
    }

    func testIOSGoesOnFromWhicheverSavesMore() {
        // Nothing here: the whole file.
        XCTAssertEqual(AudioContinuation.choose(partial: 0, resumable: nil, restSupported: true), .whole)
        // Brought past the router: the rest, also when iOS had a little of it.
        XCTAssertEqual(AudioContinuation.choose(partial: 700, resumable: nil, restSupported: true), .rest(from: 700))
        XCTAssertEqual(AudioContinuation.choose(partial: 700, resumable: 20, restSupported: true), .rest(from: 700))
        // iOS has more of it, or as much: its own bytes.
        XCTAssertEqual(AudioContinuation.choose(partial: 20, resumable: 700, restSupported: true), .resumeData)
        XCTAssertEqual(AudioContinuation.choose(partial: 0, resumable: 0, restSupported: true), .resumeData)
        XCTAssertEqual(AudioContinuation.choose(partial: 700, resumable: 700, restSupported: true), .resumeData)
    }

    func testAnOlderMacSendsNoRest() {
        XCTAssertEqual(AudioContinuation.choose(partial: 700, resumable: 20, restSupported: false), .resumeData)
        XCTAssertEqual(AudioContinuation.choose(partial: 700, resumable: nil, restSupported: false), .whole)
    }

    func testARecordOfAnOlderPudgeIsRead() throws {
        var record = TransferRecord(assetId: "a1", part: part())
        record.status = "paused"; record.resumeData = Data([1, 2]); record.receivedBytes = 300; record.resumeIdentity = "mac"
        record.resumeBytes = 280; record.restFrom = 100; record.direct = true
        let encoded = try JSONEncoder().encode(record)
        XCTAssertEqual(try JSONDecoder().decode(TransferRecord.self, from: encoded), record)
        var old = try XCTUnwrap(JSONSerialization.jsonObject(with: encoded) as? [String: Any])
        for key in ["resumeBytes", "restFrom", "direct"] { XCTAssertNotNil(old.removeValue(forKey: key), key) }
        let read = try JSONDecoder().decode(TransferRecord.self, from: JSONSerialization.data(withJSONObject: old))
        XCTAssertNil(read.resumeBytes); XCTAssertNil(read.restFrom); XCTAssertNil(read.direct)
        XCTAssertTrue(read.canResume(identity: "mac"))
    }

    /// What came past the router and the rest iOS brought are one file, also when a few more bytes
    /// were written after iOS was asked for the rest.
    func testTheRestOfAnAudiobookFileFollowsTheBytesHere() throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("audio-" + UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let content = Data((0..<50_000).map { UInt8(truncatingIfNeeded: $0 &* 7 &+ $0 / 97) })
        let partial = folder.appendingPathComponent("r1.part"), brought = folder.appendingPathComponent("tmp")
        try content.prefix(20_300).write(to: partial)
        try content.suffix(from: 20_000).write(to: brought)
        let sha = String(repeating: "ab", count: 32)
        let rest = CarriedRest(file: "r1.part", sha256: sha, sizeBytes: 50_000, offset: 20_000)
        XCTAssertEqual(rest.brought(etag: "\"\(sha)-20000\"", bytes: 30_000), rest)
        XCTAssertTrue(BackgroundCarry.fits(rest, expected: PartialDownload(sha256: sha, sizeBytes: 50_000), partialBytes: 20_300, restBytes: 30_000))
        try BackgroundCarry.keep(brought, rest, for: partial)
        try BackgroundCarry.takeIn(rest, for: partial)
        XCTAssertEqual(try Data(contentsOf: partial), content)
    }
}
