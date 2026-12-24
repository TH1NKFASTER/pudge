import XCTest
@testable import PudgeCore

/// Who answers the headphones and the lock screen: a paused audiobook is forgotten when its
/// player closes; an open episode has its own Now Playing.
final class RemoteControlsTests: XCTestCase {
    func testAPausedBookIsForgottenWhenItsPlayerClosesAndAPlayingOneGoesOn() {
        XCTAssertTrue(AudiobookDismissal.forgets(loaded: true, playing: false))
        XCTAssertFalse(AudiobookDismissal.forgets(loaded: true, playing: true))
        XCTAssertFalse(AudiobookDismissal.forgets(loaded: false, playing: false))
    }

    func testTheEpisodesNowPlayingSkipsAsTheDoubleTapAndScrubsWithinTheEpisode() {
        XCTAssertEqual(VideoNowPlaying.skipSeconds, 10)
        XCTAssertEqual(VideoNowPlaying.subtitle(label: EpisodeNumbers.label(7, end: nil)), "Episode 7")
        XCTAssertEqual(VideoNowPlaying.subtitle(label: EpisodeNumbers.label(1, end: 2)), "Episode 1–2")
        XCTAssertEqual(VideoNowPlaying.scrubTarget(seconds: 61.5, durationMs: 1_440_000), 61_500)
        XCTAssertEqual(VideoNowPlaying.scrubTarget(seconds: 5000, durationMs: 1_440_000), 1_440_000)
        XCTAssertEqual(VideoNowPlaying.scrubTarget(seconds: -3, durationMs: 1_440_000), 0)
        XCTAssertEqual(VideoNowPlaying.scrubTarget(seconds: .nan, durationMs: 1_440_000), 0)
        XCTAssertEqual(VideoNowPlaying.scrubTarget(seconds: 90, durationMs: 0), 90_000)
        XCTAssertEqual(VideoNowPlaying.shownRate(paused: true, rate: 1), 0)
        XCTAssertEqual(VideoNowPlaying.shownRate(paused: false, rate: 1.5), 1.5)
        XCTAssertEqual(VideoNowPlaying.shownRate(paused: false, rate: 0), 1)
    }
}
