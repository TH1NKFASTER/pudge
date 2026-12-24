import Foundation

/// The words the iPhone and iPad pick out besides each word's state, as the Jiten apps do
/// (JitenMPV on the Mac, the Jiten Reader extension): new words still worth adding because they
/// are frequent, and the one new word of a sentence (N+1). In subtitles, light novels and manga.
public struct WordMarks: Codable, Equatable, Sendable {
    /// Colour of new words already in a deck (DeckWordColor; nil: off, as any new word).
    public var inDeck: String?
    /// Colour of new words in no deck, up to `popularRank` in Jiten's frequency list (nil: off).
    public var popular: String?
    public var popularRank: Int
    /// Colour of the glow of a sentence's only new word (nil: off). A sentence counts from
    /// `singleWords` words; new words rarer than `singleRank` are passed over, as in JitenMPV
    /// (a name nobody learns neither is the word nor hides it).
    public var single: String?
    public var singleWords: Int
    public var singleRank: Int

    public init(inDeck: String? = nil, popular: String? = nil, popularRank: Int = WordMarks.standardPopularRank,
                single: String? = nil, singleWords: Int = WordMarks.standardSingleWords, singleRank: Int = WordMarks.standardSingleRank) {
        self.inDeck = inDeck; self.popular = popular; self.popularRank = popularRank
        self.single = single; self.singleWords = singleWords; self.singleRank = singleRank
    }

    // MARK: Settings

    public static let popularEnabledKey = "pudge.popularNewOn"
    public static let popularColorKey = "pudge.popularNewColor"
    public static let popularRankKey = "pudge.popularNewRank"
    public static let singleEnabledKey = "pudge.nPlusOneOn"
    public static let singleColorKey = "pudge.nPlusOneColor"
    public static let singleRankKey = "pudge.nPlusOneRank"
    /// Apart from the states' colours and the one of new words in a deck.
    public static let standardPopular = "#fde047"
    public static let standardPopularRank = 30_000
    /// Jiten's own: the colour of its glow, at least three words, its 15 000 most frequent.
    public static let standardSingle = "#359eff"
    public static let standardSingleWords = 3
    public static let standardSingleRank = 15_000
    /// The limits offered in Settings.
    public static let ranks = [1_000, 2_000, 3_000, 5_000, 7_500, 10_000, 15_000, 20_000, 25_000, 30_000, 40_000, 50_000, 75_000, 100_000]

    /// What is set on this device (all three are on until switched off).
    public static func current(_ defaults: UserDefaults) -> WordMarks {
        func on(_ key: String) -> Bool { defaults.object(forKey: key) as? Bool ?? true }
        func rank(_ key: String, _ standard: Int) -> Int {
            let value = defaults.integer(forKey: key)
            return value > 0 ? value : standard
        }
        return WordMarks(
            inDeck: DeckWordColor.current(enabled: on(DeckWordColor.enabledKey), saved: defaults.string(forKey: DeckWordColor.colorKey)),
            popular: on(popularEnabledKey) ? DeckWordColor.valid(defaults.string(forKey: popularColorKey), standard: standardPopular) : nil,
            popularRank: rank(popularRankKey, standardPopularRank),
            single: on(singleEnabledKey) ? DeckWordColor.valid(defaults.string(forKey: singleColorKey), standard: standardSingle) : nil,
            singleRank: rank(singleRankKey, standardSingleRank))
    }

    // MARK: Words

    /// The colour a word takes instead of its state's (nil: its state's own).
    public func color(for token: StudyToken) -> String? {
        token.isNew ? newColor(inDeck: token.inDeck, rank: token.rank) : nil
    }
    /// The same for a new word by what is known of it. A word whose decks Jiten or jpdb did not
    /// tell keeps the New colour.
    public func newColor(inDeck member: Bool?, rank: Int) -> String? {
        guard let member else { return nil }
        return member ? inDeck : rank > 0 && rank <= popularRank ? popular : nil
    }

    /// The words to glow in a text (indices of its tokens): of each sentence with exactly one
    /// new word all its occurrences. `wholeText`: a subtitle line is one sentence, whatever its stops.
    public func onlyNewWords(in paragraph: TextParagraph, wholeText: Bool = false) -> Set<Int> {
        guard single != nil, paragraph.tokens.count >= singleWords else { return [] }
        let sentences = wholeText ? [0..<Int.max] : TextUnits.sentences(paragraph.text)
        var result = Set<Int>(), index = 0
        for sentence in sentences {
            // Tokens are in the text's order: each belongs to the sentence it starts in.
            var words: [Int] = []
            while index < paragraph.tokens.count, paragraph.tokens[index].start < sentence.upperBound {
                if paragraph.tokens[index].start >= sentence.lowerBound { words.append(index) }
                index += 1
            }
            guard words.count >= singleWords else { continue }
            let new = words.filter { paragraph.tokens[$0].isNew && paragraph.tokens[$0].rank <= singleRank }
            if let first = new.first, new.allSatisfy({ paragraph.tokens[$0].key == paragraph.tokens[first].key }) { result.formUnion(new) }
        }
        return result
    }
}

extension StudyToken {
    /// New on Jiten (in a deck or in none).
    public var isNew: Bool { hasEntry && jitenState == 0 }
}

extension SubtitleLook {
    /// The theme's look of a word, in the colour of its mark when it has one.
    public func style(_ token: StudyToken?, marks: WordMarks) -> JitenWordStyle {
        var word = style(token)
        if let token, let color = marks.color(for: token) { word.text = color }
        return word
    }
}
