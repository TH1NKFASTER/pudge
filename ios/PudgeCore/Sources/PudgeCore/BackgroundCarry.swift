import Foundation
#if canImport(Darwin)
import Darwin
#endif

/// The rest of a download that iOS carries on while Pudge is not in front: of which partial
/// file (its name under the app's data folder, "video/12.part"), from which byte. Written into
/// the task (a task outlives the app) and next to the finished rest (`12.part.rest.json`).
public struct CarriedRest: Codable, Equatable, Sendable {
    public let file: String
    /// Empty: asked for before the Mac has prepared the copy (its edition comes with the answer).
    public let sha256: String
    public let sizeBytes: Int64
    public let offset: Int64
    public init(file: String, sha256: String, sizeBytes: Int64, offset: Int64) {
        self.file = file; self.sha256 = sha256; self.sizeBytes = sizeBytes; self.offset = offset
    }
    public var text: String {
        let encoder = JSONEncoder(); encoder.outputFormatting = .sortedKeys
        return (try? encoder.encode(self)).map { String(decoding: $0, as: UTF8.self) } ?? ""
    }
    public init?(text: String?) {
        guard let text, let value = try? JSONDecoder().decode(CarriedRest.self, from: Data(text.utf8)) else { return nil }
        self = value
    }
    public var known: Bool { !sha256.isEmpty }
    /// What iOS brought for it: `bytes` in a file of the edition `etag` names. Nil: something else.
    public func brought(etag: String?, bytes: Int64) -> CarriedRest? {
        if known { return bytes == sizeBytes - offset ? self : nil }
        guard let edition = BackgroundCarry.edition(etag: etag), bytes > 0 else { return nil }
        return CarriedRest(file: file, sha256: edition, sizeBytes: offset + bytes, offset: offset)
    }
    /// Its bytes continue the partial file as well as the ones `wanted` now would: the same
    /// file, from a byte that is here (of an unknown edition as far as one can tell yet).
    public func serves(_ wanted: CarriedRest) -> Bool {
        file == wanted.file && offset <= wanted.offset
            && (!known || (sha256 == wanted.sha256 && sizeBytes == wanted.sizeBytes))
    }
}

/// Downloads that go on while Pudge is not in front.
///
/// Pudge downloads an episode itself (its bytes are played while they come) and is suspended by
/// iOS 30 seconds after another app came to the front. The rest of the file is then a download
/// of iOS's own (a background URLSession): it goes on with Pudge suspended or ended, on every
/// iOS, and lands next to the partial file, which takes it in.
public enum BackgroundCarry {
    public static func restURL(for partial: URL) -> URL { partial.appendingPathExtension("rest") }
    public static func markerURL(for partial: URL) -> URL { restURL(for: partial).appendingPathExtension("json") }

    /// The partial file one of these belongs to ("12.part", its marker, what iOS brought of it).
    public static func partial(of file: URL) -> URL? {
        let name = file.lastPathComponent
        for more in ["", ".json", ".rest", ".rest.json"] where name.hasSuffix(".part" + more) {
            return file.deletingLastPathComponent().appendingPathComponent(String(name.dropLast(more.count)))
        }
        return nil
    }

    /// Where a download goes on: with iOS when Pudge is not in front and nothing keeps it running
    /// (a task of iOS's for downloads, an audiobook playing).
    public static func carries(inFront: Bool, keptRunning: Bool) -> Bool { !inFront && !keptRunning }

    /// Pudge runs and hears nothing of a download iOS carries: iOS starts those it got while
    /// Pudge was not in front when it likes (later on battery), so one that has not begun after a
    /// few seconds goes on here. One that has begun waits longer (its bytes go).
    public static func takesBack(received: Int64, quietFor seconds: Double) -> Bool {
        seconds >= (received > 0 ? 60 : 6)
    }

    /// Pudge is in front again after `away` seconds: taken back at once when it was only a moment
    /// (Control Center, a notification). What iOS got of the file goes with it, that is never
    /// more than those seconds of downloading. An episode watched while it comes is worth more of
    /// them: it plays from the bytes here, and they would come from the Mac a second time.
    public static func takesBack(away: Double, watched: Bool) -> Bool {
        away < (watched ? 45 : 10)
    }

    /// The Mac's address of the file from `offset` on, as a file of its own ("resource-rest").
    /// iOS resumes a cut background download with byte ranges it counts from the start of what
    /// was asked for: a Range header of Pudge's own would be lost there and the wrong bytes come.
    public static func route(_ route: String, from offset: Int64) -> String {
        offset > 0 ? route + (route.contains("?") ? "&" : "?") + "from=\(offset)" : route
    }

    /// The Mac's address of an episode's copy, asked for before it is prepared ("episode-content":
    /// the answer waits for that): all of it, or the rest of the part of an edition here.
    /// `place`: in the queue, which the Mac answers one after another.
    public static func episodeRoute(_ id: Int, quality: String, place: Int, _ rest: CarriedRest) -> String {
        let whole = "/api/v2/media/episodes/\(id)/content?quality=\(quality)&place=\(place)"
        return rest.offset > 0 ? route(whole + "&sha256=" + rest.sha256, from: rest.offset) : whole
    }
    /// So many episodes of a queue are handed to iOS at most.
    public static let queueLimit = 16
    /// The edition (SHA-256) an ETag of the Mac's names: "<sha256>", "<sha256>-<from>".
    public static func edition(etag: String?) -> String? {
        let value = (etag ?? "").trimmingCharacters(in: CharacterSet(charactersIn: "\" ")).prefix { $0 != "-" }
        return value.count == 64 && value.allSatisfy(\.isHexDigit) ? String(value) : nil
    }

    /// iOS finished `rest` and left it at `location` (gone when this returns): kept next to the
    /// partial file, also when Pudge was ended meanwhile and takes it in at its next start.
    public static func keep(_ location: URL, _ rest: CarriedRest, for partial: URL) throws {
        let manager = FileManager.default
        discard(for: partial)
        try manager.createDirectory(at: partial.deletingLastPathComponent(), withIntermediateDirectories: true)
        // The marker first: a rest without one is never taken in.
        try JSONEncoder().encode(rest).write(to: markerURL(for: partial), options: .atomic)
        do { try manager.moveItem(at: location, to: restURL(for: partial)) }
        catch { discard(for: partial); throw error }
        #if os(iOS)
        // Read while the device is locked too (woken by iOS, the file is checked at once).
        try? manager.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication], ofItemAtPath: restURL(for: partial).path)
        #endif
    }

    /// The rest lying next to a partial file.
    public static func kept(for partial: URL) -> CarriedRest? {
        guard let data = try? Data(contentsOf: markerURL(for: partial)),
              FileManager.default.fileExists(atPath: restURL(for: partial).path) else { return nil }
        return try? JSONDecoder().decode(CarriedRest.self, from: data)
    }

    public static func discard(for partial: URL) {
        try? FileManager.default.removeItem(at: restURL(for: partial))
        try? FileManager.default.removeItem(at: markerURL(for: partial))
    }

    /// Whether these bytes continue the partial file: the same file of the Mac, all of the rest,
    /// from where the partial file ended (or a little before: taken in partly when Pudge ended).
    public static func fits(_ rest: CarriedRest, expected: PartialDownload, partialBytes: Int64, restBytes: Int64) -> Bool {
        rest.sha256 == expected.sha256 && rest.sizeBytes == expected.sizeBytes
            && rest.offset >= 0 && restBytes == rest.sizeBytes - rest.offset
            && partialBytes >= rest.offset && partialBytes <= rest.sizeBytes
    }

    /// Takes the rest into the partial file and removes it. `written`: the bytes there so far.
    /// The space of what was taken in is given back on the way (an episode is up to 2 GB, and
    /// both files would not fit on a full device). Stopped halfway, it goes on where it was.
    public static func takeIn(_ rest: CarriedRest, for partial: URL, chunk: Int = 8 << 20, written: (Int64) -> Void = { _ in }) throws {
        let source = restURL(for: partial), manager = FileManager.default
        if rest.offset == 0 {
            // All of it came from iOS: it is the file.
            if manager.fileExists(atPath: partial.path) { try manager.removeItem(at: partial) }
            try manager.moveItem(at: source, to: partial)
            written(rest.sizeBytes)
            discard(for: partial)
            return
        }
        let reader = try FileHandle(forUpdating: source), writer = try FileHandle(forWritingTo: partial)
        defer { try? reader.close(); try? writer.close() }
        var have = Int64(try writer.seekToEnd())
        try reader.seek(toOffset: UInt64(have - rest.offset))
        while have < rest.sizeBytes {
            // Each piece's memory goes at once (Data read in a loop stays until the pool drains).
            let count = try autoreleasing { () -> Int in
                guard let data = try reader.read(upToCount: chunk), !data.isEmpty else { return 0 }
                try writer.write(contentsOf: data)
                return data.count
            }
            guard count > 0 else { throw PudgeError.invalid("The rest of the download was cut off") }
            release(reader, from: have - rest.offset, count: Int64(count))
            have += Int64(count)
            written(have)
        }
        discard(for: partial)
    }

    private static func autoreleasing<T>(_ body: () throws -> T) rethrows -> T {
        #if canImport(ObjectiveC)
        return try autoreleasepool(invoking: body)
        #else
        return try body()
        #endif
    }

    /// Gives the blocks of these bytes back to the disk (the file keeps its length); nothing
    /// happens where the file system cannot.
    private static func release(_ file: FileHandle, from start: Int64, count: Int64) {
        #if canImport(Darwin)
        let block: Int64 = 4096
        let first = (start + block - 1) / block * block, last = (start + count) / block * block
        guard last > first else { return }
        var hole = fpunchhole_t(fp_flags: 0, reserved: 0, fp_offset: off_t(first), fp_length: off_t(last - first))
        _ = fcntl(file.fileDescriptor, F_PUNCHHOLE, &hole)
        #endif
    }
}

/// How far the downloads started together are, for the progress iOS shows of them while another
/// app is in front (iOS 26: a continued processing task). iOS ends a task whose progress stands
/// still for about 30 seconds, so the count moves with every byte and is never set back.
public struct DownloadLedger: Equatable, Sendable {
    /// Steps of one download: a step is 18 KB of a 1.8 GB episode.
    public static let steps: Int64 = 100_000
    private enum State: Equatable { case waiting, running, over }
    private struct Item: Equatable { var title: String; var fraction = 0.0; var state = State.waiting; var failed = false }
    private var order: [Int] = []
    private var items: [Int: Item] = [:]
    private var shown: Int64 = 0

    public init() {}

    /// A download asked for ("Download all" adds each of its episodes) or begun.
    public mutating func add(_ id: Int, title: String, running: Bool = false) {
        if items[id] == nil { order.append(id) }
        var item = items[id] ?? Item(title: title)
        // Asked for again after it was over: it counts from the start of its share again.
        if item.state == .over { item = Item(title: title) }
        item.title = title
        if running { item.state = .running }
        items[id] = item
    }
    public mutating func progress(_ id: Int, _ fraction: Double) {
        guard items[id] != nil, items[id]?.state != .over else { return }
        items[id]?.state = .running
        items[id]?.fraction = min(1, max(0, fraction))
    }
    public mutating func finish(_ id: Int, failed: Bool = false) {
        guard items[id] != nil else { return }
        items[id]?.state = .over; items[id]?.failed = failed
    }
    /// Cancelled, or not downloaded after all: it does not count any more (one that is over does).
    public mutating func leave(_ id: Int) {
        guard items[id]?.state != .over else { return }
        items[id] = nil; order.removeAll { $0 == id }
    }

    /// Nothing waits or runs.
    public var idle: Bool { !items.values.contains { $0.state != .over } }
    public var failed: Bool { items.values.contains { $0.failed } }
    public var total: Int64 { max(1, Int64(items.count)) * Self.steps }

    /// The steps done. `alive`: something happens that cannot be measured (the Mac prepares the
    /// episode): one step more than the last time.
    public mutating func done(alive: Bool = false) -> Int64 {
        let measured = items.values.reduce(Int64(0)) { sum, item in
            sum + (item.state == .over ? Self.steps : Int64(item.fraction * Double(Self.steps)))
        }
        let limit = idle ? total : total - 1
        shown = min(limit, max(shown + (alive ? 1 : 0), measured))
        return shown
    }

    /// The download running now, or the first one waiting.
    private var current: Item? {
        let listed = order.compactMap { items[$0] }
        return listed.first { $0.state == .running } ?? listed.first { $0.state == .waiting } ?? listed.last
    }
    public var title: String { current?.title ?? "Episodes" }
    public var subtitle: String {
        guard let current else { return "" }
        let percent = "\(Int(current.fraction * 100)) %"
        guard items.count > 1 else { return "Downloading · " + percent }
        let over = items.values.filter { $0.state == .over }.count
        return "\(min(items.count, over + 1)) of \(items.count) · " + percent
    }
}
