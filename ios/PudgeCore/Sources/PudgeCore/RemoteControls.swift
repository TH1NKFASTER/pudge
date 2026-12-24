import Foundation

/// The audiobook after its player sheet went away (Done, or swiped down).
///
/// A paused book stayed loaded for good: the mini player, the lock screen and the headphones
/// kept it, so a press on the AirPods while an episode or another app's video played started
/// the book. A paused book is now forgotten there (its place is saved, Continue resumes it);
/// a playing one goes on with the mini player.
public enum AudiobookDismissal {
    public static func forgets(loaded: Bool, playing: Bool) -> Bool { loaded && !playing }
}

/// An open episode's controls outside the app (lock screen, Control Center, headphones).
public enum VideoNowPlaying {
    /// ±seconds of the lock screen's skip buttons: the double tap's step on the video.
    public static let skipSeconds: Int64 = VideoTaps.stepMs / 1000

    /// The line under the anime's title; `label`: "7", or "1–2" for a file with two episodes.
    public static func subtitle(label: String) -> String { "Episode " + label }

    /// A scrub on the lock screen (seconds) as a place in the episode (ms), within it.
    public static func scrubTarget(seconds: Double, durationMs: Int64) -> Int64 {
        guard seconds.isFinite else { return 0 }
        let target = Int64((max(0, seconds) * 1000).rounded())
        return durationMs > 0 ? min(durationMs, target) : target
    }

    /// The rate Now Playing shows: 0 while paused (the system's clock stops), else the player's.
    public static func shownRate(paused: Bool, rate: Float) -> Double {
        paused ? 0 : Double(rate > 0 ? rate : 1)
    }
}
