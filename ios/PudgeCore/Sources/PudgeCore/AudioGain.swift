import Foundation

/// The audiobook's own volume on this phone, 0–200 % (some books are recorded very quietly).
/// The percentage is loudness as heard: 200 % sounds about twice as loud as 100 % (+10 dB,
/// 3.2 times the amplitude), 50 % about half as loud. A doubled amplitude (+6 dB) was hardly
/// louder: a limiter at 0.8 of full scale squashed most of what it added.
/// Up to 100 % it is the player's volume; above it a gain on the samples (the player's audio
/// tap), with a limiter that holds loud passages just below full scale instead of clipping them.
/// Kept per book: a quiet book stays louder, the others stay at 100 %.
public enum AudioGain {
    public static let range = 0...200
    public static let normal = 100
    /// The slider's step, in percent.
    public static let step = 5
    /// Loudness doubles every +10 dB: the amplitude for a loudness ratio r is r^1.661.
    static let loudnessExponent = 0.5 / log10(2.0)
    /// The limiter holds the samples at this level (−0.9 dBFS).
    static let ceiling: Float = 0.9
    /// How fast the limiter lets go after a loud passage.
    static let releaseSeconds = 0.12

    /// A volume in whole steps within 0–200 % (anything unreadable is 100 %).
    public static func clamped(_ percent: Double) -> Int {
        guard percent.isFinite else { return normal }
        let steps = (min(Double(range.upperBound), max(Double(range.lowerBound), percent)) / Double(step)).rounded()
        return Int(steps) * step
    }
    public static func clamped(_ percent: Int) -> Int { clamped(Double(percent)) }

    /// The amplitude for a volume: 1 at 100 %, about 3.2 at 200 %, about 0.32 at 50 %.
    public static func amplitude(_ percent: Int) -> Float {
        Float(pow(Double(clamped(percent)) / Double(normal), loudnessExponent))
    }
    /// The player's own volume (AVPlayer stops at 100 %).
    public static func playerVolume(_ percent: Int) -> Float { min(1, amplitude(percent)) }
    /// The gain on the samples: above 100 % only (1 below it: the player's volume does that part).
    public static func sampleGain(_ percent: Int) -> Float { max(1, amplitude(percent)) }
    public static func text(_ percent: Int) -> String { "\(clamped(percent)) %" }

    /// What one audio tap keeps between its buffers. The gain is written by the main thread and
    /// the levels read (and reset) by it; the rest belongs to the audio thread. Plain values: no
    /// lock in the audio path.
    public struct State {
        public var gain: Float
        /// The tap's samples are Float32: the only format it changes (any other plays as it is).
        public var floatSamples = false
        /// The limiter's gain (1: not limiting) and how much of the way back to 1 it goes per frame.
        public var envelope: Float = 1
        public var release: Float = 1
        /// Since the levels were last read: the loudest sample before and after, the frames limited.
        public var inputPeak: Float = 0
        public var outputPeak: Float = 0
        public var limitedFrames = 0
        public var frames = 0
        public init(gain: Float) { self.gain = gain }

        /// The tap's format is known: its sample rate sets the release.
        public mutating func prepare(sampleRate: Double, floatSamples: Bool) {
            self.floatSamples = floatSamples
            release = Float(1 - exp(-1 / (max(8000, sampleRate.isFinite ? sampleRate : 44100) * AudioGain.releaseSeconds)))
            envelope = 1
        }
    }

    /// The gain and the limiter on Float32 frames, in place. `channels[c]` is channel c's first
    /// sample and `stride` the distance between its samples (1 when each channel has its own
    /// buffer, the channel count when they are interleaved). Every channel of a frame gets the
    /// same limiter gain; a frame never goes past the ceiling (an instant attack), and the gain
    /// comes back over about 0.1 s once the passage is quieter.
    public static func process(_ state: UnsafeMutablePointer<State>, channels: UnsafePointer<UnsafeMutablePointer<Float>>,
                               count: Int, stride: Int, frames: Int) {
        let gain = state.pointee.gain
        guard gain != 1, count > 0, frames > 0, stride > 0 else { return }
        let release = state.pointee.release
        var envelope = state.pointee.envelope
        var inputPeak = state.pointee.inputPeak
        var outputPeak = state.pointee.outputPeak
        var limited = 0
        for frame in 0..<frames {
            let at = frame * stride
            var peak: Float = 0
            for channel in 0..<count { peak = max(peak, abs(channels[channel][at])) }
            let boosted = peak * gain
            let target: Float = boosted > ceiling ? ceiling / boosted : 1
            if target < envelope { envelope = target } else { envelope += (target - envelope) * release }
            if envelope < 0.999 { limited += 1 }
            let factor = gain * envelope
            for channel in 0..<count { channels[channel][at] = min(1, max(-1, channels[channel][at] * factor)) }
            inputPeak = max(inputPeak, peak)
            outputPeak = max(outputPeak, min(1, boosted * envelope))
        }
        state.pointee.envelope = envelope
        state.pointee.inputPeak = inputPeak
        state.pointee.outputPeak = outputPeak
        state.pointee.limitedFrames += limited
        state.pointee.frames += frames
    }

    /// The levels since the last call, for the log ("in −31.2 dB, out −21.3 dB, limited 0.4 %"),
    /// and resets them; "no audio" when no frame went through the tap.
    public static func takeLevels(_ state: UnsafeMutablePointer<State>) -> String {
        let frames = state.pointee.frames
        let text: String
        if frames == 0 {
            text = "no audio through the tap"
        } else {
            let share = Double(state.pointee.limitedFrames) / Double(frames) * 100
            text = String(format: "in %.1f dB, out %.1f dB, limited %.1f %%",
                          decibels(state.pointee.inputPeak), decibels(state.pointee.outputPeak), share)
        }
        state.pointee.inputPeak = 0
        state.pointee.outputPeak = 0
        state.pointee.limitedFrames = 0
        state.pointee.frames = 0
        return state.pointee.floatSamples ? text : text + " (not Float32: left as it is)"
    }
    static func decibels(_ peak: Float) -> Double { peak > 0 ? 20 * log10(Double(peak)) : -120 }

    /// The book's volume on this phone (100 % when never set).
    public static func stored(assetId: String, _ defaults: UserDefaults = .standard) -> Int {
        guard let value = defaults.object(forKey: key(assetId)) as? NSNumber else { return normal }
        return clamped(value.doubleValue)
    }
    public static func store(_ percent: Int, assetId: String, _ defaults: UserDefaults = .standard) {
        let value = clamped(percent)
        if value == normal { defaults.removeObject(forKey: key(assetId)) } else { defaults.set(value, forKey: key(assetId)) }
    }
    static func key(_ assetId: String) -> String { "pudge.audiobookVolume." + assetId }
}
