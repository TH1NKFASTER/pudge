import Foundation

/// The audiobook player's timeline: the current chapter's start and end marked on the book's
/// track (a book of more than one chapter) and the chapter's time left by its title.
public enum ChapterTimeline {
    /// The chapter's start and end as fractions (0...1) of the book.
    public struct Marks: Equatable, Sendable {
        public let start: Double
        public let end: Double
        public init(start: Double, end: Double) { self.start = start; self.end = end }
    }

    /// The marks of the chapter at `positionMs`; nil for a book of one chapter (or none) and
    /// between chapters.
    public static func marks(positionMs: Int64, durationMs: Int64, chapters: [AudioChapter]) -> Marks? {
        let shown = NowPlayingChapters.progress(positionMs: positionMs, durationMs: durationMs, chapters: chapters)
        guard shown.count > 1, shown.number != nil, durationMs > 0 else { return nil }
        let total = Double(durationMs)
        let start = min(1, max(0, Double(shown.startMs) / total))
        let end = min(1, max(start, Double(shown.startMs + shown.durationMs) / total))
        return Marks(start: start, end: end)
    }

    /// "002 · 4:12 left": the chapter's title and what is left of it (content time, as the
    /// book's time left); nil for a book of one chapter (or none) and between chapters.
    public static func chapterLine(positionMs: Int64, durationMs: Int64, chapters: [AudioChapter]) -> String? {
        let shown = NowPlayingChapters.progress(positionMs: positionMs, durationMs: durationMs, chapters: chapters)
        guard shown.count > 1, let number = shown.number else { return nil }
        let title = NowPlayingChapters.ordered(chapters)[number - 1].title
        let left = MacCardText.clock(Double(max(0, shown.durationMs - shown.elapsedMs)) / 1000) + " left"
        return title.isEmpty ? left : title + " · " + left
    }

    /// Where a fraction of the book stands on a track `width` wide whose thumb is `thumb` wide
    /// (the thumb's centre never leaves the track): the thumb and the marks share it.
    public static func x(fraction: Double, width: Double, thumb: Double) -> Double {
        let f = fraction.isFinite ? min(1, max(0, fraction)) : 0
        return thumb / 2 + f * max(0, width - thumb)
    }

    /// The book position (ms) under `x` on that track.
    public static func position(x: Double, width: Double, thumb: Double, durationMs: Int64) -> Int64 {
        let span = width - thumb
        guard span > 0, durationMs > 0, x.isFinite else { return 0 }
        let f = min(1, max(0, (x - thumb / 2) / span))
        return Int64((f * Double(durationMs)).rounded())
    }
}

/// The book's chapter list: what is listened, where the listening is and how far into it.
public enum ChapterListening: Equatable, Sendable {
    /// Listened through (the place is past its end, or the book is finished).
    case listened
    /// The place is in it: the share of it listened (0...1).
    case current(Double)
    /// Not reached yet.
    case ahead

    public var isCurrent: Bool { if case .current = self { return true } else { return false } }

    /// Each chapter's state (in the order given) at `positionMs`. A chapter ends where its own
    /// end says, else where the next one starts (the book's end for the last).
    public static func states(chapters: [AudioChapter], positionMs: Int64, durationMs: Int64,
                              finished: Bool) -> [ChapterListening] {
        let starts = chapters.map(\.startMs).sorted()
        let position = max(0, positionMs)
        return chapters.map { chapter in
            if finished { return .listened }
            let next = starts.first { $0 > chapter.startMs } ?? max(durationMs, chapter.startMs)
            let end = chapter.endMs > chapter.startMs ? min(chapter.endMs, next) : next
            if end > chapter.startMs && position >= end { return .listened }
            guard position >= chapter.startMs, end > chapter.startMs else { return .ahead }
            return .current(min(1, max(0, Double(position - chapter.startMs) / Double(end - chapter.startMs))))
        }
    }
}
