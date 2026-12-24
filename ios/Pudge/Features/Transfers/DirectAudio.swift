import Foundation
import PudgeCore
import UIKit

/// Audiobook files straight from the Mac's Wi-Fi while Pudge runs (DirectLane). iOS has every one
/// of them from its first byte (TransferManager), over the router. When that is slow and the Mac
/// answers past it, Pudge takes them from iOS and brings them one after another; when that way is
/// lost, iOS goes on from the bytes here. When Pudge leaves the front, iOS has them again at once,
/// and Pudge goes on beside it while iOS lets it run (about 25 seconds, enough for most books).
@MainActor
final class DirectAudio {
    private unowned let app: PudgeModel
    private let manager: TransferManager
    private var watching: Task<Void, Never>?
    /// The last one begun, also when it was stopped: the next one waits for its end.
    private var last: Task<Void, Never>?
    /// The files coming this way, those iOS has to try itself, and the request for the one coming now.
    private var taken: [String] = []
    private var refused = Set<String>()
    private var request: DirectRequest?
    private let line = DirectLane.Line()
    /// Of the ones coming: the bytes of those that are complete, and of the one coming now.
    private var came: Int64 = 0
    private var here: Int64 = 0
    /// Pudge is away since then. For the log: what had come by then, and what came while it was away.
    private var leftAt: Date?
    private var atLeaving: Int64 = 0
    private var whileAway: Int64 = 0
    /// Holds the time iOS gives Pudge after it left the front.
    private var staying: Task<Void, Never>?

    init(app: PudgeModel, manager: TransferManager) { self.app = app; self.manager = manager }

    /// Some come past the router now.
    var running: Bool { !taken.isEmpty }
    private var lane: DirectLane { app.directLane }
    private var now: TimeInterval { ProcessInfo.processInfo.systemUptime }

    /// A download began, or Pudge is in front (again).
    func look() {
        guard watching == nil, begins, !manager.coming().isEmpty else { return }
        let before = last
        watching = Task { [weak self] in
            await before?.value
            await self?.watch()
            if !Task.isCancelled { self?.watching = nil }
        }
        last = watching
        if !lane.inFront { stay() }
    }
    /// In front, or just left with time to run. Not when iOS started or woke Pudge in the
    /// background, for a download it finished.
    private var begins: Bool {
        if lane.inFront { return UIApplication.shared.applicationState != .background }
        return leftAt.map { -$0.timeIntervalSinceNow < 60 } == true && lasts
    }
    /// iOS lets Pudge run on: with a moment left to end in order.
    private var lasts: Bool { lane.inFront || UIApplication.shared.backgroundTimeRemaining > 5 }

    /// iOS goes on at once: what it is given while Pudge still counts as in front begins now.
    func leftFront() {
        leftAt = Date(); atLeaving = came + here
        guard watching != nil else { return }
        stay()
        manager.giveBack(taken)
    }
    func cameToFront() {
        if leftAt != nil { whileAway += came + here - atLeaving }
        leftAt = nil
        if running {
            // Without iOS beside it they come faster.
            let ids = Set(taken)
            manager.take(ids)
            Task { await manager.drop(ids) }
        }
        look()
    }
    func stop() { watching?.cancel(); watching = nil; request?.cancel() }

    /// Away: Pudge runs until there is nothing to bring, or iOS's time for it is nearly over.
    private func stay() {
        guard staying == nil else { return }
        let media = app.media, background = media.backgroundTime("Pudge audiobooks past the router")
        staying = Task { [weak self] in
            while let self, self.watching != nil, !self.lane.inFront {
                if self.lasts { try? await Task.sleep(for: .milliseconds(500)); continue }
                AppLog.write("transfer", "audiobook: the time iOS gives Pudge is over, iOS goes on")
                self.stop()
                await self.last?.value  // the file being written is closed
            }
            media.endBackgroundTime(background)
            self?.staying = nil
        }
    }

    private func watch() async {
        refused = []
        var began = now, had = manager.routerBytes, idle = 0
        while !Task.isCancelled, let client = app.macConnection {
            let records = coming()
            guard !records.isEmpty else { return }
            // Timed from the first byte: iOS takes a moment to begin.
            if manager.routerBytes == had { began = now }
            let left = records.reduce(Int64(0)) { $0 + $1.part.sizeBytes - ($1.receivedBytes ?? 0) }
            if lane.looks(bytes: manager.routerBytes - had, seconds: now - began, left: left, client), await lane.find(client), !Task.isCancelled {
                await bring(client)
                began = now; had = manager.routerBytes; idle = 0
            } else {
                // Away and no way past the router: iOS has them, Pudge need not run.
                idle = lane.inFront ? 0 : idle + 1
                guard idle < 6 else { leftAt = .distantPast; return }
                try? await Task.sleep(for: .seconds(1))
            }
        }
    }

    private func coming() -> [TransferRecord] { manager.coming().filter { !refused.contains($0.id) } }

    private func bring(_ client: MacConnection) async {
        taken = coming().map(\.id)
        guard !taken.isEmpty else { return }
        came = 0; here = 0; atLeaving = 0; whileAway = 0
        app.media.keepScreenOn()
        let began = now
        if lane.inFront {
            let ids = Set(taken)
            manager.take(ids)
            await manager.drop(ids)
        }
        guard !Task.isCancelled else { return giveBack() }
        lane.begins(direct: true)
        let pace = Task { [weak self] in
            let slow = await self?.lane.slowsDown(bytes: { (self?.came ?? 0) + (self?.here ?? 0) }, goesOn: { !Task.isCancelled && self?.running == true })
            if slow == true { self?.request?.cancel() }
        }
        defer { pace.cancel() }
        for id in taken {
            guard !Task.isCancelled, let end = lane.open(client) else { break }
            var lost = false, refuses = false, startsOver = false
            do { came += try await bring(id, client, end); here = 0 } catch {
                came += here; here = 0
                if !Task.isCancelled {
                    startsOver = error is RangeMismatch
                    refuses = startsOver || error is MacRefusedFile || error is FileProblem
                    lost = !refuses
                    AppLog.write("transfer", "\(manager.waiting(id)?.part.fileName ?? id): "
                                 + (lost ? "the way past the router is lost" : "not taken past the router") + " (\(error.localizedDescription))")
                    // Slower than the router: the lane said so and is closed already.
                    if lost, lane.open(client) != nil { lane.lost() }
                }
            }
            let manager = self.manager
            await Task.detached(priority: .userInitiated) { [startsOver] in manager.close(id, startsOver: startsOver) }.value
            if refuses { refused.insert(id); manager.giveBack([id]) }  // iOS tries it, and says what is wrong with it
            if lost { break }
        }
        line.close()
        if leftAt != nil { whileAway += came - atLeaving }
        if came > 5_000_000 {
            AppLog.write("transfer", String(format: "audiobook: %.0f MB past the router in %.0f s (%.1f MB/s)", Double(came) / 1_000_000, now - began,
                                            Double(came) / max(1, now - began) / 1_000_000)
                         + (whileAway > 0 ? String(format: ", %.0f MB of them with Pudge away", Double(whileAway) / 1_000_000) : ""))
        }
        lane.begins(direct: false)
        giveBack()
    }
    private func giveBack() {
        let ids = taken
        taken = []
        manager.giveBack(ids)
        app.media.keepScreenOn()
    }

    /// Something is wrong with the file here, not with the way it came.
    private struct FileProblem: LocalizedError { let reason: Error; var errorDescription: String? { reason.localizedDescription } }

    /// The rest of one file; the bytes that came.
    private func bring(_ id: String, _ client: MacConnection, _ end: DirectLane.End) async throws -> Int64 {
        let manager = self.manager
        let opened = try await Task.detached(priority: .userInitiated) { () throws -> (record: TransferRecord, offset: Int64)? in
            do { return try manager.open(id) } catch { throw FileProblem(reason: error) }
        }.value
        try Task.checkCancellation()
        guard let (record, offset) = opened else { return 0 }
        let part = record.part
        if offset < part.sizeBytes {
            var request = try client.request(TransferManager.route(part))
            for (field, value) in RangedResume.headers(offset: offset, sha256: part.sha256) { request.setValue(value, forHTTPHeaderField: field) }
            let writer = PartialFileWriter(target: manager.partial(of: part), offset: offset, total: part.sizeBytes, key: part.sha256) { [weak self] bytes in
                guard manager.directProgress(id, bytes) else { return }
                Task { @MainActor in self?.here = max(0, bytes - offset) }
            }
            defer { self.request = nil }
            let result = try await lane.request(request, to: end, client, line: line, writer: writer) { self.request = $0 }
            if case .failure(let error) = result { throw error }
        }
        try await Task.detached(priority: .userInitiated) {
            do { try manager.directDone(id) } catch { throw FileProblem(reason: error) }
        }.value
        return part.sizeBytes - offset
    }
}
