import Foundation
import Network
import PudgeCore

// What downloads of files are made of: their bytes into a partial file, over the network or over
// the direct way (DirectLane), and what can go wrong with them.

/// Progress is told for every hundredth, and every two seconds on a slow connection (an episode's
/// hundredth is 18 MB; iOS ends a download shown standing still for 30 s).
final class ProgressThrottle: @unchecked Sendable {
    private var last: Double
    private var at = ProcessInfo.processInfo.systemUptime
    init(_ last: Double = 0) { self.last = last }
    func tells(_ value: Double) -> Bool {
        let now = ProcessInfo.processInfo.systemUptime
        guard value != last, abs(value - last) >= 0.01 || value >= 1 || now - at >= 2 else { return false }
        last = value; at = now
        return true
    }
}

/// The Mac answered a file download with an error (its copy is gone or changed).
struct MacRefusedFile: LocalizedError {
    let status: Int
    var errorDescription: String? { "The Mac did not send the file (HTTP \(status))" }
}
/// A resumed download answered with other bytes than asked for (RangedResume.Decision.startOver).
struct RangeMismatch: LocalizedError {
    let status: Int
    let contentRange: String
    let offset: Int64
    var errorDescription: String? { "The Mac sent other bytes than asked for (HTTP \(status), \(contentRange) for \(offset))" }
}
/// A download's bytes on their way into the partial file on disk, one call at a time (from the
/// queue of its connection). What arrived stays there when the connection is cut, so the next
/// request asks for the rest.
final class PartialFileWriter: @unchecked Sendable {
    private let target: URL
    private let offset: Int64
    private let total: Int64
    /// The copy's SHA-256: a player watching it meanwhile reads the bytes written (PartialFileShare).
    private let key: String
    private let report: (Int64) -> Void
    private var handle: FileHandle?
    private var written: Int64 = 0
    private var failure: Error?
    private var complete = false

    init(target: URL, offset: Int64, total: Int64, key: String, report: @escaping (Int64) -> Void) {
        self.target = target; self.offset = offset; self.total = total; self.key = key; self.report = report
    }

    /// The Mac's answer. Whether its body is wanted.
    func begin(status: Int, contentRange: String?) -> Bool {
        do {
            switch RangedResume.decide(status: status, contentRange: contentRange, offset: offset, total: total) {
            case .append:
                // Only the bytes before `offset` count while the file is trimmed to them.
                PartialFileShare.shared.advance(key, url: target, to: min(offset, PartialFileShare.shared.validBytes(key)))
                let file = try FileHandle(forWritingTo: target)
                try file.truncate(atOffset: UInt64(offset))
                _ = try file.seekToEnd()
                handle = file; written = offset
                PartialFileShare.shared.advance(key, url: target, to: offset)
            case .restart:
                // The whole file comes (another edition, or the Mac ignored the range): from the start.
                // A player reading the old bytes stops using them before the file is cut.
                PartialFileShare.shared.reset(key, url: target)
                guard FileManager.default.createFile(atPath: target.path, contents: nil,
                                                     attributes: [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication]) else {
                    throw CocoaError(.fileWriteUnknown)
                }
                handle = try FileHandle(forWritingTo: target); written = 0
            case .complete:
                complete = true; return false
            case .refuse:
                failure = MacRefusedFile(status: status); return false
            case .startOver:
                // Other bytes than asked for: nothing is written; the partial goes and it starts from 0.
                failure = RangeMismatch(status: status, contentRange: contentRange ?? "-", offset: offset); return false
            }
        } catch {
            failure = error; return false
        }
        report(written)
        return true
    }

    /// Whether more of them are wanted.
    func write(_ data: Data) -> Bool {
        guard failure == nil, let handle else { return false }
        do {
            try handle.write(contentsOf: data)
            written += Int64(data.count)
            PartialFileShare.shared.advance(key, url: target, to: written)
            report(written)
            return true
        } catch {
            failure = error
            return false
        }
    }

    /// The connection is over: what the download failed with.
    func end(_ error: Error?) -> Error? {
        try? handle?.close(); handle = nil
        return failure ?? (complete ? nil : error)
    }
}

/// One (ranged) GET of a file the Mac prepared over the network.
/// The session's serial delegate queue calls it, one callback at a time.
final class RangedFileDelegate: PinnedDelegate, URLSessionDataDelegate, @unchecked Sendable {
    private let writer: PartialFileWriter
    private var finish: ((Error?) -> Void)?

    init(pin: String, origin: URL, writer: PartialFileWriter, finish: @escaping (Error?) -> Void) {
        self.writer = writer; self.finish = finish
        super.init(pin: pin, origin: origin)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        let http = response as? HTTPURLResponse
        completionHandler(writer.begin(status: http?.statusCode ?? 0, contentRange: http?.value(forHTTPHeaderField: "Content-Range")) ? .allow : .cancel)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        if !writer.write(data) { dataTask.cancel() }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        finish?(writer.end(error)); finish = nil
    }
}

/// Room on the device for a download, the same rule for episodes, volumes and audiobooks.
enum DeviceSpace {
    static func free(at folder: URL) -> Int64 {
        let values = try? folder.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        return values?.volumeAvailableCapacityForImportantUsage ?? Int64.max
    }
    /// `bytes`: what is still to be written into it.
    @MainActor static func check(_ bytes: Int64, at folder: URL) throws {
        let free = free(at: folder)
        guard !StoragePolicy.fits(bytes, free: free) else { return }
        let empty = ((try? FileManager.default.attributesOfFileSystem(forPath: folder.path))?[.systemFreeSize] as? NSNumber)?.int64Value
        AppLog.write("storage", "no room for \(bytes) bytes: \(free) free, \(empty.map(String.init) ?? "?") of them empty")
        throw PudgeError.invalid("Not enough space on this \(PudgeTheme.device): the download needs \(PudgeTheme.size(bytes)) and"
                                 + " \(PudgeTheme.size(StoragePolicy.reserve)) to spare, \(PudgeTheme.size(free)) are free")
    }
}

/// The direct way ended under a download: it goes on over the router.
struct DirectWayLost: Error { let reason: Error }

/// What a download in progress runs on: a task of URLSession, or a request over the direct way.
protocol RunningTransfer: AnyObject { func cancel() }
extension URLSessionTask: RunningTransfer {}
extension DirectRequest: RunningTransfer {}
