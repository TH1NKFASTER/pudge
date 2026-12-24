import Foundation

public enum StoragePolicy {
    /// Stays free after a download.
    public static let reserve: Int64 = 500_000_000
    /// Whether `bytes` more fit. `free`: what iOS has or can make free for them, not only the empty
    /// space (a phone in use has little of that and gigabytes of caches it gives up when asked).
    public static func fits(_ bytes: Int64, free: Int64) -> Bool {
        free >= reserve && bytes <= free - reserve
    }
    public static func canEvict(_ local: LocalResource, receipt: ArchiveReceipt?, expectedGeneration: Int64, nowMs: Int64, verifiedLocallyAt: Int64? = nil) -> Bool {
        guard let receipt else { return false }
        let observed = verifiedLocallyAt ?? receipt.verifiedAt
        return local.verified && !local.pinned && !local.active && !local.transferring
            && local.generation == expectedGeneration && receipt.retained
            && receipt.resourceId == local.resourceId && receipt.sha256 == local.sha256
            && receipt.sizeBytes == local.sizeBytes && observed >= 0 && observed <= nowMs
            && nowMs - observed <= 60000
    }
}
