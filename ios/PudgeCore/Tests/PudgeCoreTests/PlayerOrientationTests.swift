import XCTest
@testable import PudgeCore

/// iPhone, as in YouTube: the player follows the phone; the full-screen button (or a swipe) turns
/// it also under Control Center's lock and holds that side until the phone is held so.
final class PlayerOrientationTests: XCTestCase {
    func testTheIPhonePlayerFollowsThePhoneOrTheButton() {
        XCTAssertEqual(PlayerOrientation.allowed(isPad: false, playerOnScreen: true, mode: .followDevice), .app)
        XCTAssertEqual(PlayerOrientation.allowed(isPad: false, playerOnScreen: true, mode: .landscape), .landscape)
        XCTAssertEqual(PlayerOrientation.allowed(isPad: false, playerOnScreen: true, mode: .portrait), .only(.portrait))
        // Closed: the app's usual orientations again.
        XCTAssertEqual(PlayerOrientation.allowed(isPad: false, playerOnScreen: false, mode: .landscape), .app)
    }

    func testTheIPadKeepsItsOrientations() {
        XCTAssertEqual(PlayerOrientation.allowed(isPad: true, playerOnScreen: true, mode: .followDevice), .app)
        XCTAssertEqual(PlayerOrientation.allowed(isPad: true, playerOnScreen: true, mode: .landscape), .app)
    }

    func testTheButtonOpensAndLeavesFullScreen() {
        // Upright phone (or Control Center's lock): held on its side until left again.
        XCTAssertEqual(PlayerOrientation.toggled(showing: .portrait, device: .portrait), .init(mode: .landscape, turn: .landscape))
        XCTAssertEqual(PlayerOrientation.toggled(showing: nil, device: nil), .init(mode: .landscape, turn: .landscape))
        XCTAssertEqual(PlayerOrientation.toggled(showing: .landscapeRight, device: .portrait), .init(mode: .followDevice, turn: .portrait))
        // The phone on its side: upright until it is held upright.
        XCTAssertEqual(PlayerOrientation.toggled(showing: .landscapeLeft, device: .landscapeLeft), .init(mode: .portrait, turn: .portrait))
        XCTAssertEqual(PlayerOrientation.toggled(showing: .portrait, device: .landscapeLeft), .init(mode: .followDevice, turn: .landscape))
    }

    func testASwipeOpensUpwardsAndLeavesDownwards() {
        XCTAssertEqual(PlayerOrientation.swiped(up: true, showing: .portrait, device: .portrait), .init(mode: .landscape, turn: .landscape))
        XCTAssertEqual(PlayerOrientation.swiped(up: false, showing: .landscapeRight, device: .landscapeRight), .init(mode: .portrait, turn: .portrait))
        XCTAssertNil(PlayerOrientation.swiped(up: true, showing: .landscapeRight, device: .portrait))
        XCTAssertNil(PlayerOrientation.swiped(up: false, showing: .portrait, device: .portrait))
    }

    func testHeldTheChosenWayThePlayerFollowsThePhoneAgain() {
        XCTAssertEqual(PlayerOrientation.deviceTurned(.landscape, to: .landscapeRight), .followDevice)
        XCTAssertEqual(PlayerOrientation.deviceTurned(.landscape, to: .portrait), .landscape)
        XCTAssertEqual(PlayerOrientation.deviceTurned(.portrait, to: .portrait), .followDevice)
        XCTAssertEqual(PlayerOrientation.deviceTurned(.portrait, to: .landscapeLeft), .portrait)
        XCTAssertEqual(PlayerOrientation.deviceTurned(.followDevice, to: .landscapeLeft), .followDevice)
    }

    func testClosedFromTheButtonsFullScreenTheAppTurnsUpright() {
        XCTAssertEqual(PlayerOrientation.closing(.landscape), .portrait)
        XCTAssertNil(PlayerOrientation.closing(.followDevice))
        XCTAssertNil(PlayerOrientation.closing(.portrait))
    }
}
