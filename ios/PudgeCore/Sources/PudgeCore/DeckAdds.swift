import Foundation

/// Where a subtitle line is in its episode (milliseconds on the video's clock). The Mac cuts the
/// frame and the line's audio from it for the word's Jiten card.
public struct DeckClip: Codable, Hashable, Sendable {
    public let episodeId: Int
    public let startMs: Int64
    public let endMs: Int64
    /// The moment the video was paused at: the frame the word was tapped on.
    public let atMs: Int64
    public init(episodeId: Int, startMs: Int64, endMs: Int64, atMs: Int64) {
        self.episodeId = episodeId; self.startMs = startMs; self.endMs = endMs; self.atMs = atMs
    }
}

/// A word on its way to a deck: kept until the Mac or the provider took it.
public struct PendingDeckAdd: Codable, Hashable, Identifiable, Sendable {
    /// The attempt (one per tap on Add).
    public let id: String
    public let provider: String
    public let wordId: Int
    public let readingIndex: Int
    /// The word as it is written in the sentence.
    public let surface: String
    public let deckId: String
    public let sentence: String
    public let clip: DeckClip?
    /// The word's state before (its colour comes back when the add is refused or cancelled).
    public let state: Int
    public let flags: Int
    public let at: Double
    /// Sent without a known answer: its decks are read before it goes again (never added twice).
    public var uncertain: Bool

    public init(id: String, provider: String, token: StudyToken, surface: String, deckId: String, sentence: String,
                clip: DeckClip?, at: Double = Date().timeIntervalSince1970, uncertain: Bool = false) {
        self.id = id; self.provider = provider; self.wordId = token.wordId; self.readingIndex = token.readingIndex
        self.surface = surface; self.deckId = deckId; self.sentence = sentence; self.clip = clip
        self.state = token.state; self.flags = token.flags; self.at = at; self.uncertain = uncertain
    }

    public var key: String { "\(wordId):\(readingIndex)" }
    /// The word as it was in the text.
    public var token: StudyToken { StudyToken(start: 0, end: 0, wordId: wordId, readingIndex: readingIndex, state: state, flags: flags) }
}

/// The frame and audio of a word added without the Mac: it cuts them when it answers.
public struct PendingDeckClip: Codable, Hashable, Sendable {
    public let wordId: Int
    public let readingIndex: Int
    public let clip: DeckClip
    public let at: Double
}

/// Words waiting to go to a deck, and clips waiting for the Mac (kept on this device).
public struct DeckAddQueue: Codable, Equatable, Sendable {
    public private(set) var adds: [PendingDeckAdd] = []
    public private(set) var clips: [PendingDeckClip] = []
    /// A clip the Mac could not take for so long is given up (its episode is gone by then).
    public static let clipSeconds: Double = 14 * 86_400

    public init() {}

    public var isEmpty: Bool { adds.isEmpty && clips.isEmpty }
    public func waiting(_ key: String) -> PendingDeckAdd? { adds.first { $0.key == key } }

    /// The word waits; an add of the same word waiting already gives way (another deck or sentence),
    /// but what may have arrived stays uncertain.
    public mutating func wait(_ add: PendingDeckAdd) {
        var add = add
        if let earlier = waiting(add.key) { add.uncertain = add.uncertain || earlier.uncertain }
        adds.removeAll { $0.key == add.key }
        adds.append(add)
    }

    /// Added, refused or cancelled.
    public mutating func settled(_ id: String) { adds.removeAll { $0.id == id } }

    public mutating func mark(_ id: String, uncertain: Bool) {
        guard let index = adds.firstIndex(where: { $0.id == id }) else { return }
        adds[index].uncertain = uncertain
    }

    public mutating func waitClip(_ add: PendingDeckAdd, at: Double = Date().timeIntervalSince1970) {
        guard let clip = add.clip else { return }
        clips.removeAll { $0.wordId == add.wordId && $0.readingIndex == add.readingIndex }
        clips.append(PendingDeckClip(wordId: add.wordId, readingIndex: add.readingIndex, clip: clip, at: at))
    }

    public mutating func settledClip(_ clip: PendingDeckClip) { clips.removeAll { $0 == clip } }

    public mutating func prune(now: Double = Date().timeIntervalSince1970) { clips.removeAll { now - $0.at > Self.clipSeconds } }

    /// Seconds until the next try while something waits and nothing changes on the network.
    public static func retryDelay(attempt: Int) -> Double { [30, 120, 600][min(max(1, attempt), 3) - 1] }

    public static func load(_ data: Data?) -> DeckAddQueue {
        data.flatMap { try? JSONDecoder().decode(DeckAddQueue.self, from: $0) } ?? DeckAddQueue()
    }
}

extension StudyToken {
    /// The word's state row once it is in a deck: "not in a deck" becomes New, any other state stays.
    public var rowInDeck: StudyStateRow {
        var value = flags | StudyToken.deckKnownFlag | StudyToken.inDeckFlag
        if wordState == "not_in_deck", let new = ReaderLook.wordStates.firstIndex(of: "new") {
            value = (value & ~(15 << 7)) | ((new + 1) << 7)
        }
        return StudyStateRow(wordId: wordId, readingIndex: readingIndex, state: state, flags: value)
    }
    /// Its row as the text has it.
    public var row: StudyStateRow { StudyStateRow(wordId: wordId, readingIndex: readingIndex, state: state, flags: flags) }
}
