import Foundation

/// A side of the screen's interface orientation (or the way the phone itself is held).
public enum ScreenSide: String, Equatable, Sendable {
    case portrait, portraitUpsideDown, landscapeLeft, landscapeRight
    public var isLandscape: Bool { self == .landscapeLeft || self == .landscapeRight }
}

/// Which way the iPhone's video player turns: with the phone, or as its full-screen button said.
public enum PlayerScreenMode: Equatable, Sendable {
    /// Upright or on its side, as the phone is held.
    case followDevice
    /// Full screen from the button while the phone is upright (or Control Center's lock is on).
    case landscape
    /// Full screen left with the button while the phone is still on its side.
    case portrait
}

/// Which orientations the app allows while the video player is (or is not) on screen, as in
/// YouTube. On the iPhone the player follows the phone: upright (the picture at the top, the
/// subtitles under it) or on its side (full screen), and opens the way the phone is held. Its
/// full-screen button (or a swipe up on the video) turns the picture on its side also with
/// Control Center's rotation lock on, which holds portrait only; the button again (or a swipe
/// down) turns it upright. The side the button chose stays until the phone itself is held that
/// way; from then on the player follows the phone again. The iPad keeps the app's orientations.
public enum PlayerOrientation {
    public enum Allowed: Equatable, Sendable {
        /// The app's usual orientations (Info.plist).
        case app
        /// Both landscape sides (following the device between them).
        case landscape
        /// One side only.
        case only(ScreenSide)
    }

    /// Where the screen turns now.
    public enum Turn: Equatable, Sendable { case landscape, portrait }

    public struct Change: Equatable, Sendable {
        public let mode: PlayerScreenMode
        public let turn: Turn
        public init(mode: PlayerScreenMode, turn: Turn) { self.mode = mode; self.turn = turn }
    }

    public static func allowed(isPad: Bool, playerOnScreen: Bool, mode: PlayerScreenMode) -> Allowed {
        guard !isPad, playerOnScreen else { return .app }
        switch mode {
        case .followDevice: return .app
        case .landscape: return .landscape
        case .portrait: return .only(.portrait)
        }
    }

    /// The full-screen button. `showing`: the side the screen shows; `device`: how the phone was
    /// last held (nil: unknown). Held that way already, the player goes on following the phone.
    public static func toggled(showing: ScreenSide?, device: ScreenSide?) -> Change {
        if showing?.isLandscape == true {
            return Change(mode: device == .portrait ? .followDevice : .portrait, turn: .portrait)
        }
        return Change(mode: device?.isLandscape == true ? .followDevice : .landscape, turn: .landscape)
    }

    /// A swipe on the video: up opens full screen, down leaves it (nil: nothing to do).
    public static func swiped(up: Bool, showing: ScreenSide?, device: ScreenSide?) -> Change? {
        guard up != (showing?.isLandscape == true) else { return nil }
        return toggled(showing: showing, device: device)
    }

    /// The phone was turned: held the way the button chose, the player follows it again.
    public static func deviceTurned(_ mode: PlayerScreenMode, to device: ScreenSide) -> PlayerScreenMode {
        switch mode {
        case .landscape where device.isLandscape: return .followDevice
        case .portrait where device == .portrait: return .followDevice
        default: return mode
        }
    }

    /// The player closes: full screen opened with the button on an upright phone turns back
    /// (Control Center's lock would leave the library on its side).
    public static func closing(_ mode: PlayerScreenMode) -> Turn? { mode == .landscape ? .portrait : nil }
}
