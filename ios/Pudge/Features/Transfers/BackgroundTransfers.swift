import Foundation
import UIKit
import PudgeCore

/// The download goes on elsewhere from the bytes here: handed to iOS when Pudge left the front,
/// or taken back from it (BackgroundCarry). No failure.
struct TransferMoved: Error {}

/// The rest of episode and volume downloads while Pudge is not in front (see BackgroundCarry):
/// a background URLSession, on every iOS. Audiobooks have one of their own (TransferManager)
/// from their first byte; an episode is downloaded by Pudge while it is in front, so that it
/// plays while it comes.
final class BackgroundTransfers: PinnedDelegate, URLSessionDownloadDelegate, @unchecked Sendable {
    let serverId: String
    /// The app's data folder: the partial files are named from it (its own path changes with
    /// every update of the app, and a task outlives one).
    private let root: URL
    private let sessionId: String
    /// The session's callbacks come one at a time on this queue; waiters are added there too.
    private let queue = OperationQueue()
    private var session: URLSession!
    private struct Waiter {
        let token: Int
        let progress: @Sendable (Int64) -> Void
        let finish: @Sendable (Error?) -> Void
    }
    private struct Heard { var bytes: Int64 = 0; var at = ProcessInfo.processInfo.systemUptime }
    private let lock = NSLock()
    private var waiters: [String: Waiter] = [:]
    private var heard: [String: Heard] = [:]
    /// What went wrong with a finished file, until its task is reported complete.
    private var failures: [Int: Error] = [:]
    private var takenBack = Set<Int>()

    init(root: URL, connection: MacConnection) throws {
        guard let origin = URL(string: connection.mac.baseURL) else { throw PudgeError.invalid("Wrong Mac") }
        self.root = root; serverId = connection.mac.serverId
        let pin = connection.mac.certificateSHA256
        sessionId = (Bundle.main.bundleIdentifier ?? "Pudge") + ".video-transfers." + connection.mac.serverId + "." + String(pin.prefix(12))
        super.init(pin: pin, origin: origin)
        queue.maxConcurrentOperationCount = 1
        let config = URLSessionConfiguration.background(withIdentifier: sessionId)
        config.sessionSendsLaunchEvents = true; config.isDiscretionary = false
        config.timeoutIntervalForResource = 3 * 86400
        // Every download reaches the Mac at once and the Mac picks the order of a queue: iOS
        // begins those waiting for a connection in any order.
        config.httpMaximumConnectionsPerHost = BackgroundCarry.queueLimit + 2
        session = URLSession(configuration: config, delegate: self, delegateQueue: queue)
    }
    /// Another Mac, or none: its downloads stop. Left valid, the session kept this object alive,
    /// and a second one with its identifier is undefined.
    func invalidate() { session.invalidateAndCancel() }

    /// The name of a partial file under the app's data folder ("video/12.part").
    func name(of partial: URL) -> String? {
        let base = root.standardizedFileURL.path + "/", path = partial.standardizedFileURL.path
        return path.hasPrefix(base) ? String(path.dropFirst(base.count)) : nil
    }

    private func tasks() async -> [(rest: CarriedRest, task: URLSessionDownloadTask)] {
        await session.allTasks.compactMap { task in
            guard let task = task as? URLSessionDownloadTask, task.state == .running || task.state == .suspended,
                  let rest = CarriedRest(text: task.taskDescription) else { return nil }
            return (rest, task)
        }
    }
    /// The files iOS carries now (also since before Pudge was ended and opened again).
    func files() async -> Set<String> { Set(await tasks().map(\.rest.file)) }
    private func made(_ rest: CarriedRest, _ request: URLRequest) -> URLSessionDownloadTask {
        let task = session.downloadTask(with: request)
        task.taskDescription = rest.text
        task.countOfBytesClientExpectsToSend = 1024
        if rest.known { task.countOfBytesClientExpectsToReceive = rest.sizeBytes - rest.offset }
        return task
    }

    /// A download whose turn has not come yet begins with iOS: nobody waits for it (`carry`
    /// does, once its turn comes).
    func begin(_ rest: CarriedRest, request: URLRequest) {
        // The Mac answers after those before it are sent and it has prepared this one: after the
        // usual minute iOS would give up and try again when it likes.
        var request = request
        request.timeoutInterval = 6 * 3600
        made(rest, request).resume()
    }

    /// Pudge runs: of those, the ones iOS has not begun wait for their turn here again (all of
    /// them after a moment away).
    func leaveOthers(away: Double?) async {
        let moment = away.map { BackgroundCarry.takesBack(away: $0, watched: false) } ?? false
        for (rest, task) in await tasks() where moment || task.countOfBytesReceived == 0 {
            let awaited = lock.withLock { () -> Bool in
                if waiters[rest.file]?.token == task.taskIdentifier { return true }
                takenBack.insert(task.taskIdentifier)
                return false
            }
            if !awaited { task.cancel() }
        }
    }

    /// Downloads nobody waits for any more (cancelled, or of a kind that starts over) stop.
    func drop(where unwanted: @Sendable (String) -> Bool) async {
        for (rest, task) in await tasks() where unwanted(rest.file) {
            AppLog.write("transfer", "\(rest.file): the download iOS carried on is not needed any more")
            task.cancel()
        }
    }

    /// iOS downloads the rest of the file; returns when it lies next to the partial one. One iOS
    /// carries already is waited for. `started` gets the task (cancelling it ends the wait),
    /// `begun`: iOS has it.
    func carry(_ wanted: CarriedRest, request: URLRequest, started: @MainActor (URLSessionTask) -> Void,
               begun: @escaping @MainActor @Sendable () -> Void, progress: @escaping @Sendable (Int64) -> Void) async throws {
        var running: (rest: CarriedRest, task: URLSessionDownloadTask)?
        for item in await tasks() where item.rest.file == wanted.file {
            if running == nil, item.rest.serves(wanted) { running = item } else { item.task.cancel() }
        }
        let rest = running?.rest ?? wanted
        let task = running?.task ?? made(rest, request)
        AppLog.write("transfer", "\(rest.file): iOS carries it on from \(rest.offset) of \(wanted.sizeBytes) bytes" + (running == nil ? "" : " (since before)"))
        let fresh = running == nil
        await started(task)
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            queue.addOperation { [self] in
                let waiter = Waiter(token: task.taskIdentifier, progress: progress, finish: { error in
                    if let error { continuation.resume(throwing: error) } else { continuation.resume() }
                })
                let replaced = lock.withLock { () -> Waiter? in
                    heard[rest.file] = Heard(bytes: fresh ? 0 : task.countOfBytesReceived)
                    return waiters.updateValue(waiter, forKey: rest.file)
                }
                replaced?.finish(CancellationError())
                if !fresh { missed(task, rest) }
            }
            if fresh { task.resume() }
            Task { @MainActor in begun() }
        }
    }
    /// A task that ended before anyone waited for it was reported already: its waiter would wait
    /// for good.
    private func missed(_ task: URLSessionDownloadTask, _ rest: CarriedRest) {
        DispatchQueue.global().asyncAfter(deadline: .now() + 3) { [self] in
            guard task.state == .completed else { return }
            finish(rest.file, token: task.taskIdentifier, nil)
        }
    }

    private func finish(_ file: String, token: Int, _ error: Error?) {
        let waiter = lock.withLock { () -> Waiter? in
            guard waiters[file]?.token == token else { return nil }
            heard[file] = nil
            return waiters.removeValue(forKey: file)
        }
        waiter?.finish(error)
    }

    /// Pudge runs: downloads iOS has not begun (or says nothing of) go on here, all of them when
    /// it was `away` from the front for a moment only (BackgroundCarry.takesBack). Whether some
    /// are still carried.
    func takeBackQuietOnes(away: Double? = nil) async -> Bool {
        let now = ProcessInfo.processInfo.systemUptime
        let (waiting, known) = lock.withLock { (waiters, heard) }
        guard !waiting.isEmpty else { return false }
        for (rest, task) in await tasks() where waiting[rest.file]?.token == task.taskIdentifier {
            let last = known[rest.file] ?? Heard(bytes: 0, at: now)
            let moment = away.map { BackgroundCarry.takesBack(away: $0, watched: PartialFileShare.shared.watched(rest.sha256)) } ?? false
            guard moment || BackgroundCarry.takesBack(received: last.bytes, quietFor: now - last.at) else { continue }
            AppLog.write("transfer", "\(rest.file): Pudge goes on itself ("
                + (moment ? "it was away for \(Int(away ?? 0)) s only" : "nothing heard from iOS for \(Int(now - last.at)) s") + ", \(last.bytes) bytes with iOS)")
            _ = lock.withLock { takenBack.insert(task.taskIdentifier) }
            task.cancel()
        }
        return true
    }
    /// The seconds Pudge did not run are not silence.
    func listenAgain() {
        let now = ProcessInfo.processInfo.systemUptime
        lock.withLock { for file in heard.keys { heard[file]?.at = now } }
    }

    // MARK: URLSessionDownloadDelegate

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didWriteData bytesWritten: Int64,
                    totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
        guard let rest = CarriedRest(text: downloadTask.taskDescription) else { return }
        let waiter = lock.withLock { () -> Waiter? in
            guard let waiter = waiters[rest.file], waiter.token == downloadTask.taskIdentifier else { return nil }
            heard[rest.file] = Heard(bytes: totalBytesWritten)
            return waiter
        }
        waiter?.progress(rest.offset + totalBytesWritten)
    }
    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        guard let rest = CarriedRest(text: downloadTask.taskDescription) else { return }
        let http = downloadTask.response as? HTTPURLResponse
        let status = http?.statusCode ?? 0
        let size = ((try? FileManager.default.attributesOfItem(atPath: location.path))?[.size] as? NSNumber)?.int64Value ?? -1
        var failure: Error?
        if ![200, 206].contains(status) { failure = MacRefusedFile(status: status) }
        else if let brought = rest.brought(etag: http?.value(forHTTPHeaderField: "ETag"), bytes: size) {
            do { try BackgroundCarry.keep(location, brought, for: root.appendingPathComponent(rest.file)) } catch { failure = error }
        } else { failure = RangeMismatch(status: status, contentRange: "\(size) bytes", offset: rest.offset) }
        AppLog.write("transfer", "\(rest.file): " + (failure.map { "what iOS brought is not used: " + $0.localizedDescription } ?? "iOS brought the last \(size) bytes"))
        if let failure { lock.withLock { failures[downloadTask.taskIdentifier] = failure } }
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard let rest = CarriedRest(text: task.taskDescription) else { return }
        let (failure, moved) = lock.withLock {
            (failures.removeValue(forKey: task.taskIdentifier), takenBack.remove(task.taskIdentifier) != nil)
        }
        if let error, !moved { AppLog.write("transfer", "\(rest.file): iOS stopped (\((error as NSError).code)): \(error.localizedDescription)") }
        // Finished in the moment it was taken back: the bytes are here.
        finish(rest.file, token: task.taskIdentifier, error == nil ? failure : moved ? TransferMoved() : error)
    }
    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        let id = sessionId
        DispatchQueue.main.async { PudgeAppDelegate.backgroundEventsDone(id) }
    }
}
