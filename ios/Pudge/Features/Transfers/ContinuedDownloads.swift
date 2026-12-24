import BackgroundTasks
import Foundation
import UIKit
import PudgeCore

/// Downloads started in Pudge go on with another app in front or the phone locked, and iOS
/// shows how far they are (iOS 26: a continued processing task). While it runs, Pudge is not
/// suspended: the whole queue goes on, with the Mac's preparation and the check of each file.
/// Where iOS has no such task, refuses it or ends it, the download running is handed to iOS
/// instead (BackgroundTransfers).
@MainActor
final class ContinuedDownloads {
    private var ledger = DownloadLedger()
    /// The running BGContinuedProcessingTask.
    private var task: BGTask?
    /// Asked for and not begun yet.
    private var asked: String?
    private var ticker: Task<Void, Never>?
    private var lastSign = 0.0
    private var named = ""
    /// iOS keeps Pudge running from now on.
    var onBegan: (() -> Void)?
    /// iOS ended it (too little progress, too much to do, or the person stopped it there).
    var onEnded: (() -> Void)?

    /// iOS keeps Pudge running for its downloads now.
    var keepsRunning: Bool { task != nil }

    func add(_ id: Int, title: String, running: Bool = false) {
        if ledger.idle { ledger = DownloadLedger() }  // the last ones are over: counted anew
        ledger.add(id, title: title, running: running)
    }
    func progress(_ id: Int, _ fraction: Double) { ledger.progress(id, fraction); sign() }
    /// Something goes on that has no measure (the Mac prepares the episode).
    func sign() { lastSign = ProcessInfo.processInfo.systemUptime }
    func finish(_ id: Int, failed: Bool = false) { ledger.finish(id, failed: failed); settle() }
    /// Cancelled, or not downloaded after all (nothing changes for one that is over).
    func leave(_ id: Int) { ledger.leave(id); settle() }

    /// Asks iOS to keep Pudge running for the downloads there are. Only while Pudge is in front.
    func ask() {
        guard #available(iOS 26.0, *), task == nil, asked == nil, !ledger.idle else { return }
        // One name for each request: a name registered twice ends the app.
        let id = (Bundle.main.bundleIdentifier ?? "Pudge") + ".downloads." + UUID().uuidString.prefix(8)
        let registered = BGTaskScheduler.shared.register(forTaskWithIdentifier: id, using: .main) { [weak self] task in
            MainActor.assumeIsolated { self?.began(task, id) }
        }
        guard registered else { AppLog.write("video", "iOS does not take downloads to go on in the background (not registered)"); return }
        let request = BGContinuedProcessingTaskRequest(identifier: id, title: ledger.title, subtitle: ledger.subtitle)
        request.strategy = .fail
        asked = id
        sign()
        Task.detached(priority: .userInitiated) { [weak self] in
            do {
                if #available(iOS 27.0, *) { try await BGTaskScheduler.shared.submitTaskRequest(request) }
                else { try BGTaskScheduler.shared.submit(request) }
            } catch {
                let reason = "\((error as NSError).code): \(error.localizedDescription)"
                await self?.refused(id, reason)
            }
        }
    }
    private func refused(_ id: String, _ reason: String) {
        guard asked == id else { return }
        asked = nil
        AppLog.write("video", "iOS does not keep Pudge running for downloads (\(reason)); it carries them on by itself instead")
    }
    private func began(_ started: BGTask, _ id: String) {
        if asked == id { asked = nil }
        guard task == nil, !ledger.idle else { started.setTaskCompleted(success: true); return }
        task = started
        named = ""
        started.expirationHandler = { [weak self] in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.ended(started) } }
        }
        AppLog.write("video", "iOS keeps Pudge running for its downloads: \(ledger.title), \(ledger.subtitle)")
        onBegan?()
        publish()
        ticker?.cancel()
        ticker = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(1))
                guard let self, self.task != nil else { return }
                self.publish()
            }
        }
    }
    private func publish() {
        guard let progress = (task as? ProgressReporting)?.progress else { return }
        // The total first: a count without one shows as "unknown".
        progress.totalUnitCount = ledger.total
        progress.completedUnitCount = ledger.done(alive: ProcessInfo.processInfo.systemUptime - lastSign < 5)
        guard #available(iOS 26.0, *), let continued = task as? BGContinuedProcessingTask else { return }
        let title = ledger.title, subtitle = ledger.subtitle
        guard named != title + subtitle else { return }
        named = title + subtitle
        continued.updateTitle(title, subtitle: subtitle)
    }
    /// The last download is over.
    private func settle() {
        guard ledger.idle, let running = task else { return }
        publish()
        close()
        running.setTaskCompleted(success: !ledger.failed)
        AppLog.write("video", "downloads over: iOS need not keep Pudge running")
    }
    private func ended(_ expired: BGTask) {
        guard task === expired else { return }
        close()
        AppLog.write("video", "iOS ended the time for downloads at \(ledger.title), \(ledger.subtitle)")
        onEnded?()
        // Pudge may be suspended right after this: the download is with iOS by then.
        Task {
            try? await Task.sleep(for: .seconds(1))
            expired.setTaskCompleted(success: false)
        }
    }
    private func close() { task = nil; ticker?.cancel(); ticker = nil }
}
