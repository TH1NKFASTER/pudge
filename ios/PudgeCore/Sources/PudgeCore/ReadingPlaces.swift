import Foundation

/// The Mac's last light-novel and manga lists, kept for the downloaded volumes' cards without it.
public struct ReadingLists: Codable, Equatable {
    public let novels: [LightNovelItem]
    public let manga: [MangaItem]
    public init(novels: [LightNovelItem], manga: [MangaItem]) { self.novels = novels; self.manga = manga }
}

extension LightNovelItem {
    /// The volume with the place read on this device. Without the Mac a downloaded volume's card
    /// showed the percentage of the day it was downloaded.
    public func read(chapter: Int, offset: Double, at: Double?, chapters: [LightNovelChapterInfo]) -> LightNovelItem {
        var item = self
        item.progress = Self.progress(chapter: chapter, offset: offset, chapters: chapters) ?? progress
        item.chapter = chapter; item.offset = offset
        if let at { item.updatedAt = max(updatedAt, at) }
        return item
    }

    public func markedFinished() -> LightNovelItem {
        var item = self
        item.finished = true
        return item
    }

    /// Characters read of the volume's (the Mac's progress_summary); nil without their numbers.
    public static func progress(chapter: Int, offset: Double, chapters: [LightNovelChapterInfo]) -> Double? {
        let total = chapters.reduce(0) { $0 + max(0, $1.characters) }
        guard total > 0 else { return nil }
        let read = chapters.reduce(0.0) { sum, item in
            let size = Double(max(0, item.characters))
            if item.index < chapter { return sum + size }
            return item.index == chapter ? sum + size * min(1, max(0, offset)) : sum
        }
        return min(1, read / Double(total))
    }
}

extension MangaItem {
    /// The volume with the page open on this device; `through`: the second page of the pair shown.
    /// `at`: when it was read here (nil: only the Mac's place, its pages read are the Mac's too).
    public func read(page: Int, through: Int?, at: Double?) -> MangaItem {
        var item = self
        item.position = page
        guard let at else { return item }
        item.readPages = max(readPages, min(pages, max(page, through ?? page) + 1))
        item.updatedAt = max(updatedAt, at)
        return item
    }
}

/// A light novel marked finished on this device that the Mac has not been told yet.
public struct PendingNovelFinish: Codable, Equatable, Sendable {
    public let book: Int
    /// The place it was finished at (an older Mac takes Finished only with a place).
    public let chapter: Int
    public let offset: Double
    public let at: Double
    /// The Mac whose volume it is.
    public let serverId: String?
    public init(book: Int, chapter: Int, offset: Double, at: Double = Date().timeIntervalSince1970, serverId: String?) {
        self.book = book; self.chapter = chapter; self.offset = offset; self.at = at; self.serverId = serverId
    }
}

/// Volumes finished here, kept until the Mac took them: Finish volume without the Mac was lost.
public struct NovelFinishes: Codable, Equatable, Sendable {
    public private(set) var items: [PendingNovelFinish] = []
    public init() {}

    public func waits(_ book: Int, serverId: String?) -> Bool { items.contains { $0.book == book && $0.serverId == serverId } }
    /// The volumes of `serverId` that wait.
    public func books(of serverId: String?) -> Set<Int> { Set(items.filter { $0.serverId == serverId }.map(\.book)) }

    public mutating func wait(_ item: PendingNovelFinish) {
        items.removeAll { $0.book == item.book && $0.serverId == item.serverId }
        items.append(item)
    }

    public mutating func settled(_ item: PendingNovelFinish) { items.removeAll { $0 == item } }

    public static func load(_ data: Data?) -> NovelFinishes {
        data.flatMap { try? JSONDecoder().decode(NovelFinishes.self, from: $0) } ?? NovelFinishes()
    }
}
