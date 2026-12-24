import Foundation
import UIKit
import PudgeCore

/// Audiobook downloads: each file is iOS's from its first byte (a background URLSession), on with
/// Pudge away or ended. While Pudge is in front and the router is slow, DirectAudio takes them and
/// brings them straight from the Mac's Wi-Fi; what is left of them then goes back to iOS. Away,
/// Pudge goes on with them beside iOS for as long as it runs.
final class TransferManager: PinnedDelegate, URLSessionDownloadDelegate, @unchecked Sendable {
    let store: LocalStore
    private var connection: MacConnection
    var onChange: (() -> Void)?
    /// Only a transfer's received bytes changed (every 0.5 s while downloading): lighter than onChange.
    var onProgress: (() -> Void)?
    private let stateLock = NSLock()
    /// Restore's "paused" and a start's "running" of the same record, one after the other: a
    /// start that began after restore checked the record could save "running" first and then
    /// get restore's "paused" over it (a running download listed as paused). Always taken
    /// before stateLock.
    private let recordLock = NSLock()
    /// Held while a file is put together and checked: one at a time, before the other two, and
    /// never waited for on the main thread.
    private let fileLock = NSLock()
    private var downloading = Set<String>()
    private var restored = false
    private var lastProgress: [String: Double] = [:]
    /// The session has ended: a task made in it now would be a crash.
    private var over = false
    /// Files that come past the router now (DirectAudio), not with iOS.
    private var direct = Set<String>()
    /// The file Pudge writes now, past the router. When iOS has it too (Pudge is away), what it
    /// brings is laid beside it.
    private var writing: String?
    /// The bytes iOS has of what it was asked for last, by file.
    private var carried: [String: Int64] = [:]
    /// Tasks iOS was told to drop for that and has not told the end of.
    private var dropped = Set<String>()
    /// How often iOS got a file again after it had to give it up.
    private var again: [String: Int] = [:]
    /// What came over the router since the start.
    private var received: Int64 = 0
    /// The Mac sends the rest of a file as a file of its own (PudgeModel.macCapabilities).
    private var restSupported: Bool {
        UserDefaults.standard.stringArray(forKey: "pudge.macCapabilities")?.contains("resource-rest") ?? false
    }
    lazy var transfers: URLSession = {
        let id = (Bundle.main.bundleIdentifier ?? "Pudge") + ".audio-transfers." + connection.mac.serverId + "." + String(pin.prefix(12))
        let config = URLSessionConfiguration.background(withIdentifier: id)
        config.sessionSendsLaunchEvents = true; config.isDiscretionary = false
        config.httpMaximumConnectionsPerHost = 2; config.timeoutIntervalForResource = 7 * 86400
        let queue = OperationQueue(); queue.maxConcurrentOperationCount = 1
        return URLSession(configuration: config, delegate: self, delegateQueue: queue)
    }()
    init(store: LocalStore, connection: MacConnection) throws {
        self.store = store; self.connection = connection
        guard let origin = URL(string: connection.mac.baseURL) else { throw PudgeError.invalid("Wrong Mac") }
        super.init(pin: connection.mac.certificateSHA256, origin: origin)
        restore()
    }
    func restore() {
        transfers.getAllTasks { [weak self] tasks in
            guard let self else { return }
            self.stateLock.lock(); self.downloading = Set(tasks.compactMap(\.taskDescription)); self.restored = true; self.stateLock.unlock()
            let active = Set(tasks.compactMap(\.taskDescription))
            var cut: [TransferRecord] = []
            // "queued" too: saved just before its task started, an app ended in between left it
            // queued with no task for good (Resume all skipped it, its space stayed reserved).
            for listed in (try? self.store.transfers()) ?? [] where ["queued", "running", "verifying"].contains(listed.status) {
                // Checked and saved with no start in between, from the record as it is now.
                self.recordLock.lock()
                // Not one started since the tasks were listed (its record says "running" by now).
                self.stateLock.lock(); let started = self.downloading.contains(listed.id) || self.direct.contains(listed.id); self.stateLock.unlock()
                if !active.contains(listed.id), !started, var record = (try? self.store.transfer(listed.id)) ?? nil,
                   ["queued", "running", "verifying"].contains(record.status) {
                    record.status = "paused"; try? self.store.saveTransfer(record)
                    if record.direct == true || self.allHere(record) { cut.append(record) }
                }
                self.recordLock.unlock()
            }
            // Pudge was ended while it brought them itself: iOS goes on from the bytes here.
            for record in cut { self.goOn(record) }
            self.notify()
        }
    }
    func updateConnection(_ client: MacConnection) {
        stateLock.lock(); connection = client; stateLock.unlock()
    }
    func cancelAll() {
        let own = stateLock.withLock { () -> Set<String> in defer { direct = [] }; return direct }
        recordLock.withLock {
            for var record in own.compactMap({ waiting($0) }) {
                record.status = "paused"; record.direct = nil; try? store.saveTransfer(record)
            }
        }
        transfers.getAllTasks { tasks in tasks.forEach { $0.cancel() } }
    }
    /// The Mac was disconnected or replaced: its downloads stop (kept as paused) and the background
    /// session ends. Left valid, it kept this manager alive, and pairing the same Mac again opened
    /// a second session with the same identifier (undefined in URLSession).
    func invalidate() {
        recordLock.withLock { stateLock.withLock { over = true } }
        transfers.invalidateAndCancel()
    }
    func notify() { DispatchQueue.main.async { [weak self] in self?.onChange?() } }
    func notifyProgress() {
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            if let onProgress = self.onProgress { onProgress() } else { self.onChange?() }
        }
    }
    @MainActor func download(_ book: AudioManifest) throws {
        try book.validate()
        let newParts = try book.resources.filter { part in
            guard let local = try store.resource(part.resourceId) else { return true }
            return !local.state.verified || local.state.sha256 != part.sha256 || !FileManager.default.fileExists(atPath: local.url.path)
        }
        let records = try store.transfers()
        // Still to come: of the downloads going on, and of this book what is not here in part.
        let pending = records.filter { ["queued", "running", "verifying"].contains($0.status) }, known = Set(pending.map(\.id))
        let going = pending.reduce(Int64(0)) { $0 + max(0, $1.part.sizeBytes - ($1.receivedBytes ?? 0)) }
        let new = newParts.filter { !known.contains($0.resourceId) }.reduce(Int64(0)) { sum, part in
            sum + part.sizeBytes - (records.first { $0.id == part.resourceId }.map(partialBytes) ?? 0)
        }
        if new > 0 { try DeviceSpace.check(going + new, at: store.directory) }
        for part in newParts {
            var record = records.first(where: { $0.id == part.resourceId }) ?? TransferRecord(assetId: book.assetId, part: part)
            guard record.part.sha256 == part.sha256 else { throw PudgeError.invalid("The resource edition changed") }
            record.status = "queued"; try store.saveTransfer(record); try start(record)
        }
        notify()
    }
    private func start(_ value: TransferRecord) throws {
        // Held until the record says "running" (see recordLock).
        recordLock.lock(); defer { recordLock.unlock() }
        stateLock.lock()
        guard !over else { stateLock.unlock(); throw PudgeError.invalid("The Mac was disconnected") }
        guard restored else { stateLock.unlock(); throw PudgeError.invalid("Restoring background downloads; try again in a few seconds") }
        let client = connection
        let inserted = !direct.contains(value.id) && downloading.insert(value.id).inserted
        stateLock.unlock()
        guard inserted else { return }
        var record = value
        if allHere(record) {
            // Pudge was ended before it was put together or checked.
            DispatchQueue.global(qos: .userInitiated).async {
                do { try self.directDone(value.id) } catch { self.failed(value.id, error) }
                self.stateLock.withLock { _ = self.downloading.remove(value.id) }
            }
            return
        }
        do {
            func request(from first: Int64) throws -> URLRequest {
                var request = try client.request(BackgroundCarry.route(Self.route(record.part), from: first))
                // Large audio waits for Wi-Fi unless cellular downloads are enabled in Settings.
                let cellular = UserDefaults.standard.bool(forKey: "pudge.cellularDownloads")
                request.allowsCellularAccess = cellular; request.allowsExpensiveNetworkAccess = cellular
                return request
            }
            // Restarting from a fresh authenticated URL also recovers sessions
            // whose opaque resume data no longer refers to the current LAN IP.
            let task: URLSessionDownloadTask
            let resumable = record.canResume(identity: client.taskIdentity) ? record.resumeBytes ?? record.receivedBytes ?? 0 : nil
            switch AudioContinuation.choose(partial: partialBytes(record), resumable: resumable, restSupported: restSupported) {
            case .resumeData:
                task = transfers.downloadTask(withResumeData: record.resumeData ?? Data())
                record.receivedBytes = resumable
            case .rest(let first):
                task = transfers.downloadTask(with: try request(from: first))
                record.restFrom = first; record.receivedBytes = first
                AppLog.write("transfer", "\(record.part.fileName): iOS goes on from \(first) of \(record.part.sizeBytes) bytes")
            case .whole:
                task = transfers.downloadTask(with: try request(from: 0))
                record.restFrom = nil; record.receivedBytes = 0
            }
            task.taskDescription = record.id
            stateLock.withLock { carried[record.id] = (record.receivedBytes ?? 0) - (record.restFrom ?? 0) }
            record.status = "running"; record.resumeData = nil; record.resumeBytes = nil; record.direct = nil
            record.message = nil; record.resumeIdentity = client.taskIdentity
            try store.saveTransfer(record); task.resume()
        } catch {
            stateLock.lock(); downloading.remove(value.id); stateLock.unlock(); throw error
        }
    }
    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        guard let id = downloadTask.taskDescription else { return }
        fileLock.withLock {
            // Complete: it came past the router first.
            guard var record = (try? store.transfer(id)) ?? nil, record.status != "complete" else { return }
            do {
                guard let response = downloadTask.response as? HTTPURLResponse, [200, 206].contains(response.statusCode) else { throw PudgeError.invalid("The Mac did not send the file") }
                let rest = CarriedRest(file: partial(of: record.part).lastPathComponent, sha256: record.part.sha256,
                                       sizeBytes: record.part.sizeBytes, offset: record.restFrom ?? 0)
                try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                try BackgroundCarry.keep(location, rest, for: partial(of: record.part))
                // Pudge writes it still: its end takes this in, or needs it no more (close).
                if stateLock.withLock({ writing == id }) { return }
                record.status = "verifying"; try store.saveTransfer(record); notify()
                try takeIn(&record)
            } catch {
                if stateLock.withLock({ writing == id }) { return }
                record.status = "failed"; record.message = error.localizedDescription; try? store.saveTransfer(record)
                AppLog.write("transfer", record.part.fileName + " failed: " + error.localizedDescription)
            }
        }
        notify()
    }

    // MARK: The files

    private var folder: URL { store.directory.appendingPathComponent("resources", isDirectory: true) }
    static func route(_ part: AudioPart) -> String { "/api/v2/resources/\(part.resourceId)/content?sha256=\(part.sha256)" }
    private static func expected(_ part: AudioPart) -> PartialDownload { PartialDownload(sha256: part.sha256, sizeBytes: part.sizeBytes) }
    private static func bytes(of url: URL) -> Int64 {
        ((try? FileManager.default.attributesOfItem(atPath: url.path))?[.size] as? NSNumber)?.int64Value ?? 0
    }
    /// What came of a file past the router, or the file on its way to being checked.
    func partial(of part: AudioPart) -> URL { folder.appendingPathComponent(part.resourceId + ".part") }
    /// The bytes of it that count: those of this edition.
    func partialBytes(_ record: TransferRecord) -> Int64 {
        let partial = partial(of: record.part)
        let marker = (try? Data(contentsOf: RangedResume.markerURL(for: partial))).flatMap { try? JSONDecoder().decode(PartialDownload.self, from: $0) }
        return RangedResume.resumeOffset(marker: marker, expected: Self.expected(record.part), partialBytes: Self.bytes(of: partial))
    }
    /// All of it came: into the partial file, or the end of it with iOS, laid beside that.
    private func allHere(_ record: TransferRecord) -> Bool {
        partialBytes(record) == record.part.sizeBytes || BackgroundCarry.kept(for: partial(of: record.part)) != nil
    }
    /// Which file the bytes of the partial one belong to.
    private func mark(_ part: AudioPart) throws {
        try JSONEncoder().encode(Self.expected(part)).write(to: RangedResume.markerURL(for: partial(of: part)), options: .atomic)
    }
    func removePartial(_ part: AudioPart) {
        let partial = partial(of: part)
        for file in [partial, RangedResume.markerURL(for: partial)] { try? FileManager.default.removeItem(at: file) }
        BackgroundCarry.discard(for: partial)
        PartialFileShare.shared.forget(url: partial)
    }
    /// What iOS brought goes behind the bytes here; then the file is the book's. (fileLock is held.)
    private func takeIn(_ record: inout TransferRecord) throws {
        let partial = partial(of: record.part), bytes = Self.bytes(of: BackgroundCarry.restURL(for: partial))
        guard let brought = BackgroundCarry.kept(for: partial),
              BackgroundCarry.fits(brought, expected: Self.expected(record.part), partialBytes: partialBytes(record), restBytes: bytes) else {
            // It does not continue them: the whole file the next time.
            let first = record.restFrom ?? 0
            removePartial(record.part); record.restFrom = nil
            throw RangeMismatch(status: 200, contentRange: "\(bytes) bytes", offset: first)
        }
        if brought.offset == 0 { try mark(record.part) }
        try BackgroundCarry.takeIn(brought, for: partial)
        try accept(&record)
    }
    /// All of the file is in the partial one: checked, it becomes the book's. (fileLock is held.)
    private func accept(_ record: inout TransferRecord) throws {
        let whole = partial(of: record.part)
        do { try FileIntegrity.verify(whole, sha256: record.part.sha256, sizeBytes: record.part.sizeBytes) }
        catch { removePartial(record.part); record.restFrom = nil; throw error }
        let ext = (record.part.fileName as NSString).pathExtension
        var final = folder.appendingPathComponent(record.part.resourceId + "." + ext)
        try FileManager.default.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication], ofItemAtPath: whole.path)
        if FileManager.default.fileExists(atPath: final.path) {
            do {
                try FileIntegrity.verify(final, sha256: record.part.sha256, sizeBytes: record.part.sizeBytes)
            } catch {
                try FileManager.default.removeItem(at: final)
                try FileManager.default.moveItem(at: whole, to: final)
            }
        } else {
            try FileManager.default.moveItem(at: whole, to: final)
        }
        removePartial(record.part)
        var values = URLResourceValues(); values.isExcludedFromBackup = true
        try final.setResourceValues(values)
        // Verified just above (the same bytes): not hashed a second time.
        try store.markVerified(record.part, at: final, hashed: record.part.sha256)
        record.status = "complete"; record.resumeData = nil; record.resumeBytes = nil; record.restFrom = nil; record.direct = nil
        record.receivedBytes = record.part.sizeBytes
        try recordLock.withLock { try store.saveTransfer(record) }
    }

    // MARK: Past the router (DirectAudio)

    /// The files on their way (not the ones being checked), in the order of the book.
    func coming() -> [TransferRecord] {
        guard stateLock.withLock({ restored && !over }) else { return [] }
        return ((try? store.transfers()) ?? []).filter { ["queued", "running"].contains($0.status) }
            .sorted { ($0.assetId, $0.part.offsetMs, $0.id) < ($1.assetId, $1.part.offsetMs, $1.id) }
    }
    /// The file still has to come (nil: it is complete, or being checked).
    func waiting(_ id: String) -> TransferRecord? {
        ((try? store.transfer(id)) ?? nil).flatMap { ["queued", "running", "paused"].contains($0.status) ? $0 : nil }
    }
    /// The bytes that came over the router since the start of Pudge.
    var routerBytes: Int64 { stateLock.withLock { received } }

    /// These come past the router from now on, until `giveBack`: iOS gets no new task for them.
    func take(_ ids: Set<String>) {
        stateLock.withLock { direct.formUnion(ids) }
        recordLock.withLock {
            for var record in ids.compactMap({ waiting($0) }) { record.direct = true; try? store.saveTransfer(record) }
        }
    }
    /// iOS lets go of them; what it has of each is kept.
    func drop(_ ids: Set<String>) async {
        for task in await transfers.allTasks {
            // Not one given back meanwhile (Pudge left the front just then): iOS goes on with it.
            guard let task = task as? URLSessionDownloadTask, let id = task.taskDescription, ids.contains(id),
                  stateLock.withLock({ direct.contains(id) && dropped.insert(id).inserted }) else { continue }
            keep(await task.cancelByProducingResumeData(), of: id)
        }
        // iOS tells the end of each in a moment (also when this was cancelled: no Task.sleep).
        for _ in 0..<100 where stateLock.withLock({ !dropped.isDisjoint(with: ids) }) {
            await withCheckedContinuation { moment in DispatchQueue.global().asyncAfter(deadline: .now() + 0.02) { moment.resume() } }
        }
    }
    /// What iOS had of a file it was told to drop.
    private func keep(_ resumeData: Data?, of id: String) {
        recordLock.withLock {
            guard let resumeData, var record = waiting(id), record.direct == true, record.resumeData == nil else { return }
            record.resumeData = resumeData
            record.resumeBytes = stateLock.withLock({ carried[id] }).map { (record.restFrom ?? 0) + $0 } ?? record.receivedBytes
            try? store.saveTransfer(record)
        }
    }
    /// Pudge writes this file now, until `close`: its record and the bytes of it in the partial
    /// file. Nil: nothing of it is missing.
    func open(_ id: String) throws -> (record: TransferRecord, offset: Int64)? {
        try fileLock.withLock { () -> (record: TransferRecord, offset: Int64)? in
            guard let record = waiting(id) else { return nil }
            let have = partialBytes(record)
            if have == 0 {
                removePartial(record.part)
                try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                try mark(record.part)
            }
            stateLock.withLock { writing = id }
            return (record, have)
        }
    }
    /// Pudge writes it no more: what iOS brought meanwhile is taken in, or iOS goes on with it.
    /// `startsOver`: the bytes here are not to be used.
    func close(_ id: String, startsOver: Bool = false) {
        fileLock.withLock {
            if startsOver, let record = waiting(id) { removePartial(record.part) }
            stateLock.withLock { writing = nil }
        }
        if !stateLock.withLock({ direct.contains(id) }), let record = waiting(id) { goOn(record) }
    }
    /// iOS goes on with these files from the bytes here (nothing happens to the ones that are complete).
    func giveBack(_ ids: [String]) {
        for id in ids {
            guard stateLock.withLock({ direct.remove(id) }) != nil, let record = waiting(id) else { continue }
            goOn(record)
        }
        notify()
    }
    private func goOn(_ value: TransferRecord) {
        var record = value
        do { try start(record) } catch {
            record.status = "paused"; record.direct = nil; record.message = error.localizedDescription; try? store.saveTransfer(record)
        }
    }
    private func failed(_ id: String, _ error: Error) {
        guard var record = waiting(id) else { return }
        record.status = "failed"; record.message = error.localizedDescription; try? store.saveTransfer(record)
        AppLog.write("transfer", record.part.fileName + " failed: " + error.localizedDescription)
        notify()
    }
    /// Whether it was written down (twice a second).
    func directProgress(_ id: String, _ bytes: Int64) -> Bool {
        let now = ProcessInfo.processInfo.systemUptime
        let tells = stateLock.withLock { () -> Bool in
            guard now - (lastProgress[id] ?? 0) >= 0.5 else { return false }
            lastProgress[id] = now
            return true
        }
        guard tells else { return false }
        recordLock.withLock {
            guard var record = (try? store.transfer(id)) ?? nil, record.status != "complete" else { return }
            // What iOS had of it is brought again: the bar waits there instead of going back.
            record.status = "running"; record.receivedBytes = min(record.part.sizeBytes, max(record.receivedBytes ?? 0, bytes))
            try? store.saveTransfer(record)
        }
        notifyProgress()
        return true
    }
    /// All of the file is here (allHere).
    func directDone(_ id: String) throws {
        defer { notify() }
        try fileLock.withLock {
            guard var record = try store.transfer(id), record.status != "complete" else { return }
            let whole = partialBytes(record) == record.part.sizeBytes
            record.status = "verifying"; try store.saveTransfer(record); notify()
            do { if whole { try accept(&record) } else { try takeIn(&record) } } catch {
                record.status = "running"; try? store.saveTransfer(record)
                throw error
            }
        }
        stateLock.withLock { _ = direct.remove(id) }
        // iOS had it too (Pudge is away): no more.
        transfers.getAllTasks { [self] tasks in
            for task in tasks where task.taskDescription == id && stateLock.withLock({ dropped.insert(id).inserted }) { task.cancel() }
        }
    }

    // MARK: iOS's answers

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        if let id = task.taskDescription {
            stateLock.lock(); downloading.remove(id); lastProgress.removeValue(forKey: id)
            let own = dropped.remove(id) != nil, taken = direct.contains(id), written = writing == id; stateLock.unlock()
            if own || taken || written {
                // Taken by DirectAudio: no failure and no pause. Given back since: iOS has it again.
                // One Pudge writes beside iOS goes on from there (close).
                keep((error as NSError?)?.userInfo[NSURLSessionDownloadTaskResumeData] as? Data, of: id)
                if own, !taken, let record = waiting(id) { goOn(record) }
            } else if let error, var record = try? store.transfers().first(where: { $0.id == id }) {
                record.status = (error as NSError).code == NSURLErrorCancelled ? "paused" : "failed"
                record.message = error.localizedDescription
                // Resume data kept before stays when this error brings none, or the next start
                // downloads from 0.
                if let data = (error as NSError).userInfo[NSURLSessionDownloadTaskResumeData] as? Data {
                    record.resumeData = data; record.resumeBytes = record.receivedBytes
                }
                try? store.saveTransfer(record)
                AppLog.write("transfer", record.part.fileName + " " + record.status + ": " + error.localizedDescription)
                // Not the file's fault, nor the Mac's ("Lost connection to background transfer
                // service" while Pudge was suspended): iOS gets it again, a few times.
                if TransferRetry.isTransient(error), stateLock.withLock({ again[id, default: 0] += 1; return again[id, default: 0] <= 3 }) { goOn(record) }
            } else if error == nil, let record = waiting(id) {
                goOn(record)  // Pudge wrote it when it came, and closed it just now: it is taken in
            }
        }
        notify()
    }
    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didWriteData bytesWritten: Int64,
                    totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
        guard let id = downloadTask.taskDescription else { return }
        let now = ProcessInfo.processInfo.systemUptime
        stateLock.lock()
        received += bytesWritten
        carried[id] = totalBytesWritten
        let previous = lastProgress[id] ?? 0
        if now - previous < 0.5 || direct.contains(id) || writing == id { stateLock.unlock(); return }
        lastProgress[id] = now; stateLock.unlock()
        recordLock.withLock {
            guard var record = waiting(id) else { return }  // complete meanwhile, or being checked
            record.receivedBytes = max(0, min(record.part.sizeBytes, (record.restFrom ?? 0) + totalBytesWritten))
            try? store.saveTransfer(record)
        }
        notifyProgress()
    }
    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        guard let id = session.configuration.identifier else { return }
        DispatchQueue.main.async { PudgeAppDelegate.backgroundEventsDone(id) }
    }
}
