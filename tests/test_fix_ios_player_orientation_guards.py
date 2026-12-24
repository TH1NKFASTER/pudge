"""iPhone: the video player turns as in YouTube. It follows the phone (upright or on its side);
its full-screen button and a swipe up or down on the video turn it also with Control Center's
rotation lock on, and hold that side until the phone is held so; the app's orientations come
back when it closes; the iPad is unchanged. (Before, a lock button kept the side shown;
tests/test_fix_ios_gate_cards_and_upright_player.py.)

policy: the iPhone/iPad app (Swift) builds and runs only in Xcode on the Mac. The rule is PudgeCore
code with XCTest (PlayerOrientationTests); the wiring is guarded by reading the Swift source.
"""

from __future__ import annotations

from source_policy import source

WATCH = "ios/Pudge/UI/WatchScreen.swift"


def test_rule_and_xctests() -> None:
    core = source("ios/PudgeCore/Sources/PudgeCore/PlayerOrientation.swift")
    assert "guard !isPad, playerOnScreen else { return .app }" in core
    tests = source("ios/PudgeCore/Tests/PudgeCoreTests/PlayerOrientationTests.swift")
    for name in (
        "testTheIPhonePlayerFollowsThePhoneOrTheButton",
        "testTheIPadKeepsItsOrientations",
        "testTheButtonOpensAndLeavesFullScreen",
        "testASwipeOpensUpwardsAndLeavesDownwards",
        "testHeldTheChosenWayThePlayerFollowsThePhoneAgain",
        "testClosedFromTheButtonsFullScreenTheAppTurnsUpright",
    ):
        assert f"func {name}()" in tests


def test_the_app_delegate_asks_the_gate_and_the_player_drives_it() -> None:
    app = source("ios/Pudge/App/PudgeApp.swift")
    assert "supportedInterfaceOrientationsFor window: UIWindow?) -> UIInterfaceOrientationMask {" in app
    assert "PlayerOrientationGate.mask" in app
    watch = source(WATCH)
    gate = watch.split("enum PlayerOrientationGate {", 1)[1].split("\nstruct VideoPlayerScreen", 1)[0]
    assert "current.setNeedsUpdateOfSupportedInterfaceOrientations()" in gate
    assert "guard !isPad, let turn else { return }" in gate
    assert (
        "scene.requestGeometryUpdate(.iOS(interfaceOrientations: turn == .landscape ? .landscape : .portrait))"
        in gate
    )
    assert "case .app: return isPad ? .all : .allButUpsideDown" in gate
    player = watch.split("struct VideoPlayerScreen: View {", 1)[1]
    appear = player.split("        .onAppear {\n            // The text size of the earlier", 1)[1].split(
        "\n        }\n", 1
    )[0]
    assert "PlayerOrientationGate.apply(playerOnScreen: true, mode: screenMode)" in appear
    assert "UIDevice.current.beginGeneratingDeviceOrientationNotifications()" in appear
    gone = player.split("        .onDisappear {\n", 1)[1].split("\n        }\n", 1)[0]
    assert (
        "PlayerOrientationGate.apply(playerOnScreen: false, mode: screenMode, "
        "turn: PlayerOrientation.closing(screenMode))" in gone
    )
    assert "UIDevice.current.endGeneratingDeviceOrientationNotifications()" in gone
    # Held the way the button chose: it follows the phone again.
    assert "let mode = PlayerOrientation.deviceTurned(screenMode, to: side)" in player
    # The full-screen button is the iPhone's only.
    assert "if UIDevice.current.userInterfaceIdiom != .pad { fullScreenButton }" in player
    assert (
        "turnScreen(PlayerOrientation.toggled(showing: PlayerOrientationGate.currentSide, device: deviceSide))"
        in player
    )
    assert '.accessibilityIdentifier("player-full-screen")' in player
    # A swipe on the picture, never while it is zoomed (the finger pans it then).
    layer = watch.split("struct VideoGestureLayer", 1)[1].split("final class PlayerTouchView", 1)[0]
    assert "if recognizer is UISwipeGestureRecognizer { return !layer.zoomed }" in layer
    assert "onSwipe: { up in swiped(up: up) })" in player
