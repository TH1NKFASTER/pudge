import Foundation
import AVFoundation
import MediaPlayer
import MediaToolbox
import Combine
import UIKit
import PudgeCore

@MainActor
final class AudioPlayerService: ObservableObject {
    @Published var book: AudioManifest?
    @Published var positionMs: Int64 = 0
    @Published var playing = false { didSet { if oldValue, !playing { heardAt = Date().timeIntervalSince1970 } } }
    /// When the audio last stopped playing (the reader: heard after or before the volume was read?).
    private(set) var heardAt: Double?
    @Published var rate: Float = 1
    /// The book's own volume, 0–200 % (AudioGain): kept per book on this phone.
    @Published private(set) var volumePercent = AudioGain.normal
    @Published var message: String? { didSet { if let message { AppLog.write("player", message) } } }
    @Published var sleepRemaining: Int?
    /// Screens with their own audio controls (the reader); the mini player hides meanwhile.
    @Published var embeddedControls = 0
    let store: LocalStore
    let deviceId: String
    var onCheckpoint: ((String) -> Void)?
    /// The app's Bookmark action (PudgeModel.addBookmark), for the lock screen / Watch bookmark command.
    var onBookmark: (() -> Void)?
    private(set) var sessionId = ""
    private var sequence: Int64 = 0
    private var baseRevision: Int64 = 0
    private var player: AVPlayer?
    private var observer: Any?
    private var ended: NSObjectProtocol?
    private var statusObservation: NSKeyValueObservation?
    private var systemObservers: [NSObjectProtocol] = []
    private var partIndex = 0
    private var generation = 0
    private var seeking = false
    /// Paused before a jump finished: the player is not at positionMs (a new player starts at 0).
    /// The place stays the jump's target, and Play jumps there first.
    private var needsSeek = false
    private var lastSaved = 0.0
    private var sleepDeadline: Double?
    /// Where the sleep timer's "End of chapter" stops playback; nil without one.
    @Published private(set) var sleepChapterEnd: Int64?
    private var resumeAfterInterruption = false
    private var handedOff = false
    private var confirmedPositionMs: Int64 = 0
    private var artwork: MPMediaItemArtwork?
    /// The cover the artwork was made of (its SHA-256: a new cover of the same book is another).
    private var artworkKey: String?
    /// The cover being decoded off the main thread (one at a time).
    private var artworkLoading: String?
    private var lastNowPlaying = 0.0
    private var lastChapterTitle: String?
    /// The current item's gain above 100 % (its audio tap reads it); nil until one is needed.
    private var gainBox: AudioGainBox?
    private var lastGainLevels = 0.0
    init(store: LocalStore, deviceId: String) {
        self.store = store; self.deviceId = deviceId
        configureSystem()
    }
    func play(_ book: AudioManifest, position: Int64? = nil) async throws {
        guard try store.ready(book) else { throw PudgeError.invalid("Download the whole audiobook first") }
        if position == nil, player != nil, let current = self.book, current.assetId == book.assetId,
           current.editionId == book.editionId {
            // "Continue" on the book already loaded: its place is the live one (the stored one is
            // up to 5 s older, and starting again jumped back and began a new session).
            if !playing { resume() }
            return
        }
        let saved = try position ?? store.localPosition(assetId: book.assetId, editionId: book.editionId)
        let over = position == nil && AudiobookFinish.startsOver(positionMs: saved, durationMs: book.durationMs)
        let start = over ? 0 : saved
        stop(releaseSession: false)
        self.book = book; sessionId = UUID().uuidString.lowercased(); sequence = 0
        volumePercent = AudioGain.stored(assetId: book.assetId)
        handedOff = false; confirmedPositionMs = min(book.durationMs, max(0, start))
        baseRevision = try store.revision(assetId: book.assetId)
        var protected: [String] = []
        let session = sessionId
        do {
            for part in book.parts {
                try store.setProtection(resourceId: part.resourceId, active: true)
                protected.append(part.resourceId)
            }
            // Off the main thread (Xcode: "AVAudioSession Hang Risk"): the media server can block.
            try await PlayerAudioSession.activateSpokenAudio()
            // Stopped, or another book started, while the session was being activated.
            guard sessionId == session, self.book?.assetId == book.assetId else { return }
            AppLog.write("player", "play \(book.title) at \(start) ms")
            playing = true
            try await seek(min(book.durationMs, max(0, start)), reason: over ? "reset" : "seek")
        } catch {
            // Another book started meanwhile: this one's failure is not its end.
            guard sessionId == session else { throw error }
            generation += 1
            removeObservers()
            player?.pause(); player = nil; playing = false
            for resourceId in protected { try? store.setProtection(resourceId: resourceId, active: false) }
            self.book = nil; sessionId = ""
            MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
            throw error
        }
    }
    /// `nextFile`: playback going on into the book's next file, not a jump.
    func seek(_ target: Int64, reason: String = "seek", nextFile: Bool = false) async throws {
        guard let book else { return }
        reclaimSession()
        let location = try AudioTimeline(book).locate(min(book.durationMs, max(0, target)))
        generation += 1; let ticket = generation
        seeking = true; needsSeek = false
        defer { if ticket == generation { seeking = false } }
        positionMs = min(book.durationMs, max(0, target))
        if !nextFile, let waited = sleepChapterEnd {
            sleepChapterEnd = NowPlayingChapters.sleepEnd(waited, positionMs: positionMs, chapters: book.chapters)
        }
        if player == nil || partIndex != location.index {
            removeObservers()
            guard let copy = try store.resource(book.parts[location.index].resourceId), copy.state.verified else { throw PudgeError.invalid("Local file unavailable") }
            let item = AVPlayerItem(url: copy.url)
            player = AVPlayer(playerItem: item); partIndex = location.index
            gainBox = nil; applyVolume(volumePercent, to: item)
            statusObservation = item.observe(\.status, options: [.new]) { [weak self] item, _ in
                Task { @MainActor in
                    guard let self, self.player?.currentItem === item, item.status == .failed else { return }
                    self.message = item.error?.localizedDescription ?? "The audio file cannot be played"
                    self.pause(reason: "interruption")
                }
            }
            observer = player?.addPeriodicTimeObserver(forInterval: CMTime(seconds: 0.5, preferredTimescale: 1000), queue: .main) { [weak self] time in
                Task { @MainActor in self?.tick(time) }
            }
            ended = NotificationCenter.default.addObserver(forName: .AVPlayerItemDidPlayToEndTime, object: item, queue: .main) { [weak self] _ in
                Task { @MainActor in
                    guard let self, self.player?.currentItem === item else { return }
                    await self.nextPart()
                }
            }
        }
        let part = book.parts[location.index]
        let playbackDuration = part.playbackDurationMs ?? part.durationMs
        let local = Double(location.localMs) * Double(playbackDuration) / Double(part.durationMs) / 1000
        let success = await player?.seek(to: CMTime(seconds: local, preferredTimescale: 1000), toleranceBefore: .zero, toleranceAfter: .zero) ?? false
        guard ticket == generation else { return }
        seeking = false
        guard success else {
            // Paused for real, and the lock screen told: audio went on while the screen said
            // paused, and the next headphone press resumed instead of pausing.
            failJump("The player did not confirm the jump"); throw PudgeError.invalid("The player did not confirm the jump")
        }
        capturePosition()
        guard abs(positionMs - min(book.durationMs, max(0, target))) <= 1000 else {
            failJump("The player did not confirm the exact position")
            throw PudgeError.invalid("The player did not confirm the exact position")
        }
        confirmedPositionMs = positionMs
        if playing { player?.playImmediately(atRate: rate) }
        save(reason); nowPlaying()
    }
    private func failJump(_ text: String) {
        player?.pause(); playing = false; capturePosition(); nowPlaying(); message = text
    }
    func jump(_ seconds: Int64) { Task { try? await seek(positionMs + seconds * 1000) } }
    /// ±15 s (the player's, the reader's and the lock screen's buttons): stops at a chapter's start.
    func skip(_ seconds: Int64) {
        guard let book else { return }
        let target = NowPlayingChapters.skipTarget(positionMs: positionMs, deltaMs: seconds * 1000,
                                                   chapters: book.chapters, durationMs: book.durationMs)
        Task { try? await seek(target) }
    }
    /// Next chapter (lock screen, headphones, Watch): the next chapter's start; nothing on the last one.
    func nextChapter() {
        guard let book, let target = NowPlayingChapters.nextStart(positionMs: positionMs, chapters: book.chapters) else { return }
        Task { try? await seek(target, reason: "chapter") }
    }
    /// Previous chapter: restarts the current chapter when more than 3 s of it is played, else the previous one.
    func previousChapter() {
        guard let book else { return }
        let target = NowPlayingChapters.previousStart(positionMs: positionMs, chapters: book.chapters)
        Task { try? await seek(target, reason: "chapter") }
    }
    func pause(reason: String = "pause") {
        resumeAfterInterruption = false; player?.pause(); playing = false
        if let deadline = sleepDeadline {
            // A sleep timer waits while paused (the countdown on screen stops too): a 20-minute
            // call used to end the book's 15-minute timer at once when playback came back.
            sleepRemaining = max(0, Int(ceil(deadline - ProcessInfo.processInfo.systemUptime)))
            sleepDeadline = nil
        }
        if seeking { generation += 1; player?.currentItem?.cancelPendingSeeks(); seeking = false; needsSeek = true }
        capturePosition(); save(reason); nowPlaying()
    }
    func resume() {
        guard player != nil else { return }
        if player?.currentItem?.status == .failed || player?.status == .failed {
            // A failed item (after a media-services reset, say) never plays again: a new player
            // from the place reached (the screen said playing with no sound).
            generation += 1; removeObservers(); player = nil; needsSeek = true
        }
        if sleepDeadline == nil, let remaining = sleepRemaining, remaining > 0 {
            sleepDeadline = ProcessInfo.processInfo.systemUptime + Double(remaining)
        }
        reclaimSession(); playing = true
        let over = book.map { AudiobookFinish.startsOver(positionMs: positionMs, durationMs: $0.durationMs) } ?? false
        if needsSeek || over {
            // The jump was cut short by a pause: finish it (it starts playback when it lands). At
            // the book's very end: from the beginning.
            let target = over ? 0 : positionMs
            Task { [weak self] in
                do { try await self?.seek(target, reason: over ? "reset" : "seek") } catch { self?.message = error.localizedDescription }
            }
            nowPlaying(); return
        }
        save("periodic"); player?.playImmediately(atRate: rate); nowPlaying()
    }
    private func reclaimSession() {
        guard handedOff, let book else { return }
        handedOff = false; sessionId = UUID().uuidString.lowercased(); sequence = 0
        baseRevision = (try? store.revision(assetId: book.assetId)) ?? baseRevision
    }
    func pauseForHandoff(operationId: String, assetId: String, sourceSessionId: String?) throws -> AudioCheckpoint {
        if let saved = try store.handoffCheckpoint(operationId: operationId) { return saved }
        guard let book, book.assetId == assetId, sessionId == sourceSessionId, !seeking,
              player?.currentItem?.status == .readyToPlay else { throw PudgeError.invalid("The listening source changed or is not ready yet") }
        player?.pause(); playing = false; capturePosition()
        sequence += 1
        let checkpoint = try AudioCheckpoint.make(book: book, deviceId: deviceId, sessionId: sessionId,
            sequence: sequence, revision: baseRevision, positionMs: positionMs, reason: "handoff")
        try store.bindHandoff(operationId: operationId, checkpoint: checkpoint)
        handedOff = true; resumeAfterInterruption = false
        sleepDeadline = nil; sleepChapterEnd = nil; sleepRemaining = nil
        nowPlaying()
        return checkpoint
    }
    func setRate(_ rate: Float) {
        self.rate = min(3, max(0.5, rate)); if playing { player?.rate = self.rate }; nowPlaying()
    }
    /// The volume slider let go (or still for a moment): kept for this book.
    func setVolume(_ percent: Int) {
        volumePercent = AudioGain.clamped(percent)
        if let book { AudioGain.store(volumePercent, assetId: book.assetId) }
        applyVolume(volumePercent)
        AppLog.write("player", "volume \(volumePercent) %")
    }
    /// While the volume slider moves: heard at once, nothing published. Publishing every step
    /// redrew the whole player (its chapter list too) many times a second: the slider lagged.
    func previewVolume(_ percent: Int) { applyVolume(AudioGain.clamped(percent)) }
    /// The volume on the current item: AVPlayer's own volume up to 100 %, above it the audio
    /// tap's gain (made once per item, when first needed; the slider then only changes its gain).
    private func applyVolume(_ percent: Int, to item: AVPlayerItem? = nil) {
        player?.volume = AudioGain.playerVolume(percent)
        let gain = AudioGain.sampleGain(percent)
        if let gainBox { gainBox.gain = gain; return }
        guard gain > 1, let item = item ?? player?.currentItem else { return }
        let box = AudioGainBox(gain: gain)
        gainBox = box
        lastGainLevels = ProcessInfo.processInfo.systemUptime
        Task { [weak self] in
            let mix = await AudioGainTap.mix(for: item, box: box)
            guard let self, self.gainBox === box, self.player?.currentItem === item else { return }
            // Without a tap (no audio track found, say) the book plays at 100 % at most.
            if let mix { item.audioMix = mix; AppLog.write("player", "volume tap attached") }
            else { AppLog.write("player", "volume above 100 % unavailable for this file") }
        }
    }
    /// Every 30 s while a book plays above 100 %: what went through the tap (Settings → Share
    /// diagnostics report): "no audio through the tap" would say the boost is not heard.
    private func logGainLevels(_ now: TimeInterval) {
        guard playing, volumePercent > AudioGain.normal, let gainBox, now - lastGainLevels >= 30 else { return }
        lastGainLevels = now
        AppLog.write("player", "volume \(volumePercent) %: " + AudioGain.takeLevels(gainBox.state))
    }
    func setSleep(minutes: Int?, chapterEnd: Bool = false) {
        // Set while paused: it starts counting when playback does.
        sleepDeadline = playing ? minutes.map { ProcessInfo.processInfo.systemUptime + Double($0 * 60) } : nil
        sleepChapterEnd = chapterEnd ? book?.chapters.first(where: { $0.endMs > positionMs })?.endMs : nil
        sleepRemaining = minutes.map { $0 * 60 }
    }
    func stop(releaseSession: Bool = true) {
        if book != nil { pause(reason: "stop") }
        generation += 1; removeObservers(); player = nil; needsSeek = false; gainBox = nil
        if let book { for part in book.parts { try? store.setProtection(resourceId: part.resourceId, active: false) } }
        sleepDeadline = nil; sleepChapterEnd = nil; sleepRemaining = nil
        book = nil; playing = false
        artwork = nil; artworkKey = nil; artworkLoading = nil; lastChapterTitle = nil
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
        // Forgotten: the headphones, the lock screen and Control Center no longer reach it (a
        // press on the AirPods started the book while an episode or another app's video played).
        NowPlayingCommands.setEnabled(false)
        // Release the audio session so the Dynamic Island / lock screen player disappears (off
        // the main thread, after any activation still queued).
        if releaseSession { PlayerAudioSession.deactivate() }
    }
    /// The player sheet went away (Done, or swiped down): a paused book is forgotten (its place
    /// is saved; Continue resumes it), a playing one goes on with the mini player.
    func playerDismissed() {
        guard AudiobookDismissal.forgets(loaded: book != nil, playing: playing) else { return }
        AppLog.write("player", "forgotten when its player closed: \(book?.title ?? "")")
        stop()
    }
    private func removeObservers() {
        statusObservation = nil
        if let observer { player?.removeTimeObserver(observer) }; observer = nil
        if let ended { NotificationCenter.default.removeObserver(ended) }; ended = nil
    }
    private func capturePosition() {
        if needsSeek { return }  // positionMs is the unfinished jump's target, not where the player is
        guard let player, player.currentItem?.status == .readyToPlay, player.currentTime().seconds.isFinite else {
            positionMs = confirmedPositionMs; return
        }
        updatePosition(player.currentTime()); confirmedPositionMs = positionMs
    }
    private func updatePosition(_ time: CMTime) {
        guard let book, book.parts.indices.contains(partIndex), time.seconds.isFinite else { return }
        let part = book.parts[partIndex]
        let canonical = time.seconds * Double(part.durationMs) / Double(part.playbackDurationMs ?? part.durationMs) * 1000
        positionMs = min(book.durationMs, max(part.offsetMs, part.offsetMs + Int64(canonical.rounded())))
    }
    private func tick(_ time: CMTime) {
        guard !seeking else { return }
        capturePosition()
        let now = ProcessInfo.processInfo.systemUptime
        if playing && now - lastSaved >= 5 { save("periodic") }
        if let sleepDeadline { sleepRemaining = max(0, Int(ceil(sleepDeadline - now))) }
        if playing && ((sleepDeadline.map { now >= $0 } ?? false) || (sleepChapterEnd.map { positionMs >= $0 } ?? false)) {
            pause(); self.sleepDeadline = nil; sleepChapterEnd = nil; sleepRemaining = nil
        }
        // iOS extrapolates elapsed time from the rate; refresh on chapter change
        // or every 5 s to correct drift instead of rebuilding it twice a second.
        let chapter = book?.chapters.last(where: { $0.startMs <= positionMs })?.title
        if chapter != lastChapterTitle || now - lastNowPlaying >= 5 { nowPlaying() }
        logGainLevels(now)
    }
    func snapshot(_ reason: String) { if !seeking { capturePosition() }; save(reason) }
    func save(_ reason: String) {
        guard let book, !sessionId.isEmpty, !handedOff else { return }
        do {
            sequence += 1
            let checkpoint = try AudioCheckpoint.make(book: book, deviceId: deviceId, sessionId: sessionId,
                                                       sequence: sequence, revision: baseRevision, positionMs: positionMs, reason: reason)
            try store.enqueue(checkpoint); lastSaved = ProcessInfo.processInfo.systemUptime
            onCheckpoint?(reason)
        } catch { message = "Position not saved: " + error.localizedDescription; player?.pause(); playing = false }
    }
    private func nextPart() async {
        guard let book, playing, !handedOff else { return }
        if partIndex + 1 < book.parts.count {
            do { try await seek(book.parts[partIndex + 1].offsetMs, reason: "chapter", nextFile: true) } catch { message = error.localizedDescription; pause() }
        } else {
            positionMs = book.durationMs; player?.pause(); playing = false
            // The book ended before its sleep timer: a timer left running paused the next Play at once.
            sleepDeadline = nil; sleepChapterEnd = nil; sleepRemaining = nil
            save("finish"); nowPlaying()
        }
    }
    private func nowPlaying() {
        guard let book else { return }
        lastNowPlaying = ProcessInfo.processInfo.systemUptime
        let chapter = book.chapters.last(where: { $0.startMs <= positionMs })?.title
        lastChapterTitle = chapter
        // The chapter's progress (the whole book without chapters); a scrub there is chapter time.
        let shown = NowPlayingChapters.progress(positionMs: positionMs, durationMs: book.durationMs, chapters: book.chapters)
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: book.title,
            MPMediaItemPropertyArtist: chapter ?? "Pudge",
            MPMediaItemPropertyAlbumTitle: book.seriesTitle ?? book.title,
            MPMediaItemPropertyPlaybackDuration: Double(shown.durationMs) / 1000,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: Double(shown.elapsedMs) / 1000,
            MPNowPlayingInfoPropertyPlaybackRate: playing ? Double(rate) : 0.0,
            MPNowPlayingInfoPropertyDefaultPlaybackRate: Double(rate),
            MPNowPlayingInfoPropertyMediaType: MPNowPlayingInfoMediaType.audio.rawValue,
            MPNowPlayingInfoPropertyChapterCount: shown.count,
        ]
        if let number = shown.number { info[MPNowPlayingInfoPropertyChapterNumber] = number - 1 }
        if let art = currentArtwork(book) { info[MPMediaItemPropertyArtwork] = art }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
        // Chapter buttons only for a book with chapters; the speed shown is the app's.
        NowPlayingCommands.setEnabled(true)
        let commands = MPRemoteCommandCenter.shared()
        let skip = NSNumber(value: NowPlayingChapters.skipSeconds)
        commands.skipForwardCommand.preferredIntervals = [skip]
        commands.skipBackwardCommand.preferredIntervals = [skip]
        let hasChapters = !book.chapters.isEmpty
        commands.nextTrackCommand.isEnabled = hasChapters && NowPlayingChapters.nextStart(positionMs: positionMs, chapters: book.chapters) != nil
        commands.previousTrackCommand.isEnabled = hasChapters
        commands.changePlaybackRateCommand.isEnabled = true
    }
    /// Lock screen / Dynamic Island artwork from the downloaded cover, made once per cover (by
    /// its SHA-256: the Mac's new cover of the same book replaced nothing when kept by resource)
    /// and decoded off the main thread (a large cover stalled the player's tick). Until it is
    /// ready Now Playing shows none; then it is set again.
    private func currentArtwork(_ book: AudioManifest) -> MPMediaItemArtwork? {
        guard let cover = book.cover else { return nil }
        if artworkKey == cover.sha256, let artwork { return artwork }
        guard artworkLoading != cover.sha256 else { return nil }
        // A cover not downloaded yet is tried again on the next update, not never.
        guard let local = try? store.resource(cover.resourceId), local.state.verified, local.state.sha256 == cover.sha256 else { return nil }
        let url = local.url, key = cover.sha256, asset = book.assetId
        artworkLoading = key
        Task {
            let image = await Task.detached(priority: .utility) {
                DownsampledImage.load(url, maxPixels: AudioPlayerService.artworkPixels)
            }.value
            guard self.artworkLoading == key else { return }
            self.artworkLoading = nil
            // Another book or another cover meanwhile: this one is not shown.
            guard let image, self.book?.assetId == asset, self.book?.cover?.sha256 == key else { return }
            self.artworkKey = key
            self.artwork = Self.makeArtwork(image)
            self.nowPlaying()
        }
        return nil
    }
    nonisolated private static let artworkPixels = 1024
    /// MediaPlayer calls the artwork handler off the main thread: build it outside
    /// the main actor so the closure is not main-actor isolated.
    nonisolated private static func makeArtwork(_ image: UIImage) -> MPMediaItemArtwork {
        MPMediaItemArtwork(boundsSize: image.size) { _ in image }
    }
    private func configureSystem() {
        let commands = MPRemoteCommandCenter.shared()
        commands.playCommand.addTarget { [weak self] _ in Task { @MainActor in self?.resume() }; return .success }
        commands.pauseCommand.addTarget { [weak self] _ in Task { @MainActor in self?.pause() }; return .success }
        commands.togglePlayPauseCommand.addTarget { [weak self] _ in Task { @MainActor in guard let self else { return }; if self.playing { self.pause() } else { self.resume() } }; return .success }
        // ±skip as the app's buttons (lock screen / Dynamic Island / Watch show these).
        let skip = NowPlayingChapters.skipSeconds
        commands.skipForwardCommand.preferredIntervals = [NSNumber(value: skip)]
        commands.skipBackwardCommand.preferredIntervals = [NSNumber(value: skip)]
        // Next / previous track are chapter jumps (headphones' double / triple press, Watch, CarPlay).
        commands.nextTrackCommand.isEnabled = false; commands.previousTrackCommand.isEnabled = false
        commands.nextTrackCommand.addTarget { [weak self] _ in Task { @MainActor in self?.nextChapter() }; return .success }
        commands.previousTrackCommand.addTarget { [weak self] _ in Task { @MainActor in self?.previousChapter() }; return .success }
        // The app's speeds (its speed menus); a change here is the app's speed (setRate), and back.
        commands.changePlaybackRateCommand.supportedPlaybackRates = NowPlayingChapters.rates.map { NSNumber(value: $0) }
        commands.changePlaybackRateCommand.addTarget { [weak self] event in
            guard let event = event as? MPChangePlaybackRateCommandEvent else { return .commandFailed }
            let rate = NowPlayingChapters.supportedRate(event.playbackRate)
            Task { @MainActor in self?.setRate(rate) }; return .success
        }
        // Bookmark: the player's Bookmark (PudgeModel.addBookmark through onBookmark).
        commands.bookmarkCommand.isEnabled = true
        commands.bookmarkCommand.localizedTitle = "Bookmark"
        commands.bookmarkCommand.addTarget { [weak self] _ in
            Task { @MainActor in guard let self, self.book != nil else { return }; self.onBookmark?() }; return .success
        }
        commands.skipForwardCommand.addTarget { [weak self] _ in Task { @MainActor in self?.skip(skip) }; return .success }
        commands.skipBackwardCommand.addTarget { [weak self] _ in Task { @MainActor in self?.skip(-skip) }; return .success }
        commands.changePlaybackPositionCommand.addTarget { [weak self] event in
            guard let event = event as? MPChangePlaybackPositionCommandEvent else { return .commandFailed }
            let seconds = event.positionTime
            Task { @MainActor in
                // Now Playing shows the chapter: the scrub is a place in it.
                guard let self, let book = self.book else { return }
                let target = NowPlayingChapters.scrubTarget(seconds: seconds, positionMs: self.positionMs,
                                                            durationMs: book.durationMs, chapters: book.chapters)
                try? await self.seek(target)
            }
            return .success
        }
        // Nothing loaded yet: off until a book plays (nowPlaying) or an episode opens.
        NowPlayingCommands.setEnabled(false)
        systemObservers.append(NotificationCenter.default.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
            Task { @MainActor in
                guard let self, let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt,
                      let type = AVAudioSession.InterruptionType(rawValue: raw) else { return }
                if type == .began { let wasPlaying = self.playing; self.pause(reason: "interruption"); self.resumeAfterInterruption = wasPlaying }
                else {
                    let options = AVAudioSession.InterruptionOptions(rawValue: note.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0)
                    if self.resumeAfterInterruption && options.contains(.shouldResume) {
                        try? await PlayerAudioSession.activateSpokenAudio()
                        // Paused (or interrupted again) meanwhile: it stays paused.
                        if self.resumeAfterInterruption { self.resume() }
                    }
                    self.resumeAfterInterruption = false
                }
            }
        })
        systemObservers.append(NotificationCenter.default.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) { [weak self] note in
            Task { @MainActor in if note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt == AVAudioSession.RouteChangeReason.oldDeviceUnavailable.rawValue { self?.pause(reason: "interruption") } }
        })
    }
}

/// The remote commands (lock screen, Control Center, headphones, Apple Watch) on or off as a
/// whole: off while nothing is loaded, so the system gives the headphones' presses to the app
/// that plays (the audiobook's and an episode's targets stay; they answer only for what is open).
enum NowPlayingCommands {
    @MainActor static func setEnabled(_ enabled: Bool) {
        let commands = MPRemoteCommandCenter.shared()
        for command in [commands.playCommand, commands.pauseCommand, commands.togglePlayPauseCommand,
                        commands.skipForwardCommand, commands.skipBackwardCommand, commands.changePlaybackPositionCommand,
                        commands.changePlaybackRateCommand, commands.bookmarkCommand,
                        commands.nextTrackCommand, commands.previousTrackCommand] {
            command.isEnabled = enabled
        }
    }
}

/// The state one audio tap keeps (AudioGain.State: the gain, the limiter, the levels for the
/// log), at a fixed address: the main thread writes the gain, the audio thread the rest.
final class AudioGainBox {
    let state = UnsafeMutablePointer<AudioGain.State>.allocate(capacity: 1)
    init(gain: Float) { state.initialize(to: AudioGain.State(gain: gain)) }
    deinit { state.deinitialize(count: 1); state.deallocate() }
    var gain: Float {
        get { state.pointee.gain }
        set { state.pointee.gain = newValue }
    }
}

/// Volume above 100 % (AVPlayer's own volume stops there): an audio processing tap on the item's
/// audio track multiplies the samples by the box's gain, with a limiter just below full scale
/// (AudioGain.process). The tap holds the box until it is finalized.
enum AudioGainTap {
    static func mix(for item: AVPlayerItem, box: AudioGainBox) async -> AVAudioMix? {
        guard let track = try? await item.asset.loadTracks(withMediaType: .audio).first else { return nil }
        var callbacks = MTAudioProcessingTapCallbacks(
            version: Int32(kMTAudioProcessingTapCallbacksVersion_0),
            clientInfo: Unmanaged.passRetained(box).toOpaque(),
            init: tapInit, finalize: tapFinalize, prepare: tapPrepare, unprepare: nil, process: tapProcess)
        var tap: MTAudioProcessingTap?
        let flags = MTAudioProcessingTapCreationFlags(kMTAudioProcessingTapCreationFlag_PostEffects)
        guard MTAudioProcessingTapCreate(kCFAllocatorDefault, &callbacks, flags, &tap) == noErr, let tap else { return nil }
        let parameters = AVMutableAudioMixInputParameters(track: track)
        parameters.audioTapProcessor = tap
        let mix = AVMutableAudioMix()
        mix.inputParameters = [parameters]
        return mix
    }
    private static func box(_ tap: MTAudioProcessingTap) -> AudioGainBox {
        Unmanaged<AudioGainBox>.fromOpaque(MTAudioProcessingTapGetStorage(tap)).takeUnretainedValue()
    }
    private static let tapInit: MTAudioProcessingTapInitCallback = { _, clientInfo, storage in
        storage.pointee = clientInfo
    }
    private static let tapFinalize: MTAudioProcessingTapFinalizeCallback = { tap in
        Unmanaged<AudioGainBox>.fromOpaque(MTAudioProcessingTapGetStorage(tap)).release()
    }
    private static let tapPrepare: MTAudioProcessingTapPrepareCallback = { tap, _, format in
        let description = format.pointee
        let float32 = description.mFormatFlags & kAudioFormatFlagIsFloat != 0 && description.mBitsPerChannel == 32
        AudioGainTap.box(tap).state.pointee.prepare(sampleRate: description.mSampleRate, floatSamples: float32)
        AppLog.write("player", "volume tap ready: \(description.mChannelsPerFrame) ch, \(Int(description.mSampleRate)) Hz"
                     + (float32 ? "" : ", not Float32 (left as it is)"))
    }
    private static let tapProcess: MTAudioProcessingTapProcessCallback = { tap, frames, _, buffers, framesOut, flagsOut in
        guard MTAudioProcessingTapGetSourceAudio(tap, frames, buffers, flagsOut, nil, framesOut) == noErr else { return }
        let state = AudioGainTap.box(tap).state
        guard state.pointee.floatSamples, state.pointee.gain != 1 else { return }
        let list = UnsafeMutableAudioBufferListPointer(buffers)
        guard list.count > 0 else { return }
        // One buffer per channel, or one buffer with the channels interleaved.
        let interleaved = list.count == 1 && list[0].mNumberChannels > 1
        let channels = interleaved ? Int(list[0].mNumberChannels) : list.count
        var count = Int(framesOut.pointee)
        for buffer in list {
            count = min(count, Int(buffer.mDataByteSize) / MemoryLayout<Float>.size / (interleaved ? channels : 1))
        }
        guard count > 0 else { return }
        withUnsafeTemporaryAllocation(of: UnsafeMutablePointer<Float>.self, capacity: channels) { pointers in
            for channel in 0..<channels {
                guard let data = (interleaved ? list[0] : list[channel]).mData else { return }
                pointers[channel] = data.assumingMemoryBound(to: Float.self) + (interleaved ? channel : 0)
            }
            AudioGain.process(state, channels: UnsafePointer(pointers.baseAddress!), count: channels,
                              stride: interleaved ? channels : 1, frames: count)
        }
    }
}
