import Foundation

/// A side of the screen's interface orientation.
public enum ScreenSide: String, Equatable, Sendable {
    case portrait, portraitUpsideDown, landscapeLeft, landscapeRight
    public var isLandscape: Bool { self == .landscapeLeft || self == .landscapeRight }
}

/// The video player's own rotation lock: follow the device or stay on one side.
public enum PlayerRotationLock: Equatable, Sendable {
    case followDevice
    case locked(ScreenSide)
}

/// Which orientations the app allows while the video player is (or is not) on screen.
/// On the iPhone the player follows the phone: upright (the picture at the top, the subtitles
/// under it) or on its side, so it opens the way the phone is held (it used to open upright and
/// turn to landscape a moment later). Its lock button keeps the side shown now, landscape or
/// upright: Control Center's rotation lock on the iPhone holds portrait only, so watching lying
/// down on the side takes the player's own lock. The iPad keeps the app's orientations (its
/// rotation lock holds the current one).
public enum PlayerOrientation {
    public enum Allowed: Equatable, Sendable {
        /// The app's usual orientations (Info.plist).
        case app
        /// Both landscape sides (following the device between them).
        case landscape
        /// One side only.
        case only(ScreenSide)
    }

    public static func allowed(isPad: Bool, playerOnScreen: Bool, lock: PlayerRotationLock) -> Allowed {
        guard !isPad, playerOnScreen else { return .app }
        switch lock {
        case .followDevice: return .app
        case .locked(let side): return side == .portraitUpsideDown ? .only(.portrait) : .only(side)
        }
    }

    /// The lock button: locked → follow the device; following → lock the side shown now
    /// (unknown: the usual landscape side, home on the right).
    public static func toggled(_ lock: PlayerRotationLock, current: ScreenSide?) -> PlayerRotationLock {
        switch lock {
        case .locked: return .followDevice
        case .followDevice:
            guard let current else { return .locked(.landscapeRight) }
            return .locked(current == .portraitUpsideDown ? .portrait : current)
        }
    }

    public static func isLocked(_ lock: PlayerRotationLock) -> Bool { lock != .followDevice }
}
