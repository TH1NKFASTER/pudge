import XCTest
@testable import PudgeCore

/// iPhone: the player follows the phone (upright or on its side) and opens the way the phone is
/// held; its lock keeps the side shown (Control Center's lock holds portrait only).
final class PlayerOrientationTests: XCTestCase {
    func testTheIPhonePlayerFollowsThePhoneAndItsLockHoldsTheSideShown() {
        XCTAssertEqual(PlayerOrientation.allowed(isPad: false, playerOnScreen: true, lock: .followDevice), .app)
        XCTAssertEqual(PlayerOrientation.allowed(isPad: false, playerOnScreen: true, lock: .locked(.landscapeLeft)), .only(.landscapeLeft))
        XCTAssertEqual(PlayerOrientation.allowed(isPad: false, playerOnScreen: true, lock: .locked(.portrait)), .only(.portrait))
        XCTAssertEqual(PlayerOrientation.allowed(isPad: false, playerOnScreen: true, lock: .locked(.portraitUpsideDown)), .only(.portrait))
        // Closed: the app's usual orientations again.
        XCTAssertEqual(PlayerOrientation.allowed(isPad: false, playerOnScreen: false, lock: .locked(.landscapeLeft)), .app)
    }

    func testTheIPadKeepsItsOrientations() {
        XCTAssertEqual(PlayerOrientation.allowed(isPad: true, playerOnScreen: true, lock: .followDevice), .app)
        XCTAssertEqual(PlayerOrientation.allowed(isPad: true, playerOnScreen: true, lock: .locked(.landscapeRight)), .app)
    }

    func testTheLockButtonKeepsTheSideShownAndUnlocks() {
        XCTAssertEqual(PlayerOrientation.toggled(.followDevice, current: .landscapeLeft), .locked(.landscapeLeft))
        XCTAssertEqual(PlayerOrientation.toggled(.followDevice, current: .landscapeRight), .locked(.landscapeRight))
        XCTAssertEqual(PlayerOrientation.toggled(.followDevice, current: .portrait), .locked(.portrait))
        XCTAssertEqual(PlayerOrientation.toggled(.followDevice, current: nil), .locked(.landscapeRight))
        XCTAssertEqual(PlayerOrientation.toggled(.locked(.landscapeLeft), current: .landscapeLeft), .followDevice)
        XCTAssertEqual(PlayerOrientation.toggled(.locked(.portrait), current: .portrait), .followDevice)
        XCTAssertTrue(PlayerOrientation.isLocked(.locked(.landscapeLeft)))
        XCTAssertFalse(PlayerOrientation.isLocked(.followDevice))
    }
}
