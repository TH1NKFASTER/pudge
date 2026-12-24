import Foundation

/// How an audiobook's file goes on with iOS (a background download, over the router) after a part
/// of it came straight from the Mac's Wi-Fi: from the bytes here, from those iOS has itself, or
/// from the start.
public enum AudioContinuation: Equatable, Sendable {
    /// Nothing of it is here.
    case whole
    /// iOS goes on from its own bytes (its resume data).
    case resumeData
    /// The rest from this byte on, as a file of its own: the bytes before it lie in the partial file.
    case rest(from: Int64)

    /// Whichever saves more. `partial`: the bytes in the partial file; `resumable`: those the
    /// resume data stands for (nil: there is none that counts); `restSupported`: the Mac sends
    /// the rest of a file as a file of its own ("resource-rest").
    public static func choose(partial: Int64, resumable: Int64?, restSupported: Bool) -> AudioContinuation {
        if restSupported, partial > (resumable ?? 0) { return .rest(from: partial) }
        return resumable == nil ? .whole : .resumeData
    }
}

/// Audiobooks to download that the Mac has not prepared yet, in the order they were asked for:
/// each stays until its download begins, it is cancelled, or the Mac has it no longer.
public struct WantedBooks: Equatable, Sendable {
    public private(set) var assets: [String]
    public init(_ assets: [String] = []) { self.assets = assets }
    public func contains(_ asset: String) -> Bool { assets.contains(asset) }
    public mutating func ask(_ asset: String) { if !contains(asset) { assets.append(asset) } }
    public mutating func forget(_ asset: String) { assets.removeAll { $0 == asset } }
    /// Prepared: true once, for whoever learns it first (the answer to the request, or a catalog).
    public mutating func take(_ asset: String) -> Bool {
        guard contains(asset) else { return false }
        forget(asset)
        return true
    }
    /// After a complete catalog: what it no longer lists is gone from the Mac.
    public mutating func keep(listed: [String]) { assets.removeAll { !listed.contains($0) } }
}
