import Foundation

/// The iPhone's setting for new words that are already in one of the user's decks: a colour of
/// their own, so a word in the New colour is one still to add. Used in subtitles, light novels
/// and manga alike; a word whose decks Jiten or jpdb did not tell keeps the New colour.
public enum DeckWordColor {
    public static let enabledKey = "pudge.deckNewColorOn"
    public static let colorKey = "pudge.deckNewColor"
    /// Apart from every state colour of the Mac (red, amber, green, teal, orange, grey, blue).
    public static let standard = "#a78bfa"

    /// The colour in use (nil: switched off, these words look like any new word).
    public static func current(enabled: Bool, saved: String?) -> String? { enabled ? valid(saved) : nil }

    /// "#rrggbb" in lower case; anything else is the standard colour.
    public static func valid(_ value: String?, standard: String = DeckWordColor.standard) -> String {
        guard let value = value?.lowercased(), value.count == 7, value.hasPrefix("#"),
              value.dropFirst().allSatisfy({ $0.isASCII && $0.isHexDigit }) else { return standard }
        return value
    }
}
