import Foundation

/// Files straight from the Mac's Wi-Fi to this device's, past the router (peer-to-peer Wi-Fi, as
/// AirDrop uses it). Over the router every byte is on the air twice, Mac to router and router to
/// here, on one channel: a 2.4 GHz router leaves a download 1-2 MB/s. The Mac opens a listener for
/// it when asked (POST /api/v2/direct, its iphone_direct.py) and answers with where to find it.
public struct DirectOffer: Codable, Equatable, Sendable {
    public let name: String
    public let type: String
    public init(name: String, type: String) { self.name = name; self.type = type }
}

/// Which way the downloads go: over the router first, over the direct way while it gives more.
public struct DirectWay: Equatable, Sendable {
    /// A router that gives this much is not what a download waits for (bytes per second).
    public static let fastEnough = 8_000_000.0
    /// The first seconds of a download say little about its speed.
    public static let settles: TimeInterval = 4
    /// The rest is here over the router before a change of way pays.
    public static let worth: TimeInterval = 15
    /// How long the Mac's listener is sure to be open after its last use (it closes it after 90 s).
    public static let stays: TimeInterval = 60

    /// Measured over the router (0: not yet).
    public private(set) var routerSpeed = 0.0
    /// It gave more than the router the last time the device was near the Mac (kept over a start).
    public private(set) var works: Bool
    private var losses = 0, slows = 0
    private var notBefore: TimeInterval = 0
    public init(works: Bool = false) { self.works = works }

    /// What came over the router in the first `seconds` of a download or since.
    public mutating func router(bytes: Int64, seconds: TimeInterval) {
        if seconds >= Self.settles, bytes > 0 { routerSpeed = Double(bytes) / seconds }
    }
    /// Whether a download over the router with `left` bytes to go looks for the direct way now.
    public func looks(left: Int64, now: TimeInterval) -> Bool {
        guard now >= notBefore else { return false }
        guard routerSpeed > 0 else { return works }
        return routerSpeed < Self.fastEnough && Double(left) > routerSpeed * Self.worth
    }
    /// Whether a download stays with the direct way at this speed. It works then: lost later, it is looked for again soon.
    public mutating func keeps(speed: Double) -> Bool {
        guard speed > routerSpeed * 1.1 else { return false }
        works = true; losses = 0; slows = 0
        return true
    }
    /// Lost: it reaches as far as one room, and a locked device leaves it. With Pudge in front it is
    /// looked for again soon (the device may be on its way to the Mac), else after 20 s, 40 s … 160 s.
    public mutating func lost(now: TimeInterval, inFront: Bool) {
        notBefore = now + (inFront ? 5 : min(160, 20 * pow(2, Double(losses))))
        losses = min(losses + 1, 10)
    }
    /// The Mac does not answer there. In front that means: too far away.
    public mutating func notFound(now: TimeInterval, inFront: Bool) {
        if inFront { works = false }
        lost(now: now, inFront: inFront)
    }
    /// It gave no more than the router: tried again after 1, 2, 4 … 10 minutes.
    public mutating func slower(now: TimeInterval) {
        notBefore = now + min(600, 60 * pow(2, Double(slows)))
        slows = min(slows + 1, 10)
    }
    /// Pudge is in front again: what kept them apart may be over.
    public mutating func again() { losses = 0; slows = 0; notBefore = 0 }
}

/// Which way a running download comes, where that is worth a word under it.
public enum DownloadWay: Equatable, Sendable {
    case router, direct, outOfReach
    public var note: String? {
        switch self {
        case .router: return nil
        case .direct: return "Straight from the Mac's Wi‑Fi"
        case .outOfReach: return "The router is slow: close to the Mac it comes many times faster"
        }
    }
}

/// The head of an HTTP/1.1 answer, and the request it answers, as they go over a connection of
/// our own: URLSession does not use peer-to-peer Wi-Fi.
public struct HTTPHead: Equatable, Sendable {
    public let status: Int
    private let fields: [String: String]
    public func value(_ name: String) -> String? { fields[name.lowercased()] }

    /// Longer than any the Mac sends: no answer of its.
    static let limit = 64 * 1024

    /// The head at the start of `data` and where its body begins there; nil: more of it is to come.
    public static func read(_ data: Data) throws -> (head: HTTPHead, body: Data.Index)? {
        guard let end = data.range(of: Data("\r\n\r\n".utf8)) else {
            guard data.count < limit else { throw URLError(.badServerResponse) }
            return nil
        }
        let lines = String(decoding: data[data.startIndex..<end.lowerBound], as: UTF8.self).components(separatedBy: "\r\n")
        let first = lines[0].split(separator: " ", maxSplits: 2)
        guard first.count >= 2, first[0].hasPrefix("HTTP/1."), let status = Int(first[1]) else { throw URLError(.badServerResponse) }
        var fields: [String: String] = [:]
        for line in lines.dropFirst() {
            guard let colon = line.firstIndex(of: ":") else { throw URLError(.badServerResponse) }
            fields[line[..<colon].lowercased()] = line[line.index(after: colon)...].trimmingCharacters(in: .whitespaces)
        }
        return (HTTPHead(status: status, fields: fields), end.upperBound)
    }

    /// `request` (without a body) as bytes; the connection ends with its answer, unless `keeps`.
    public static func bytes(of request: URLRequest, keeps: Bool = false) throws -> Data {
        guard let url = request.url, let host = url.host, let parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { throw URLError(.badURL) }
        var lines = [(request.httpMethod ?? "GET") + " " + (parts.percentEncodedPath.isEmpty ? "/" : parts.percentEncodedPath)
                     + (parts.percentEncodedQuery.map { "?" + $0 } ?? "") + " HTTP/1.1", "Host: " + host]
        for (name, value) in (request.allHTTPHeaderFields ?? [:]).sorted(by: { $0.key < $1.key }) { lines.append(name + ": " + value) }
        if !keeps { lines.append("Connection: close") }
        // A line break inside a value would begin a header of its own.
        guard !lines.contains(where: { $0.contains(where: \.isNewline) }) else { throw URLError(.badURL) }
        return Data((lines.joined(separator: "\r\n") + "\r\n\r\n").utf8)
    }
}

#if canImport(Network)
import CryptoKit
import Network

/// A connection of the direct way. With another app in front a new one takes 2-3 s: the files of a
/// book come one after another over the same one.
public final class DirectConnection: @unchecked Sendable {
    fileprivate let connection: NWConnection
    fileprivate let queue = DispatchQueue(label: "pudge.direct", qos: .userInitiated)
    /// On `queue`: the last answer was read to its end, and the Mac waits for the next request.
    fileprivate var waits = false
    public init(_ connection: NWConnection) { self.connection = connection }
    /// It takes another request (the Mac closes it after a few seconds without one).
    public var stands: Bool { queue.sync { waits } }
    public func close() {
        queue.async { [self] in
            waits = false
            connection.stateUpdateHandler = nil
            connection.cancel()
        }
    }
}

/// One file of the Mac over the direct way. Everything of it happens on the queue of its connection,
/// one call at a time: `head` (false: the body is not wanted), then `body`, then `finish` once.
public final class DirectRequest: @unchecked Sendable {
    private let way: DirectConnection
    private var connection: NWConnection { way.connection }
    private let keeps: Bool
    private let request: Data
    private let head: (HTTPHead) -> Bool
    private let body: (Data) -> Bool
    private var finish: ((Error?) -> Void)?
    private let patience: TimeInterval
    private var queue: DispatchQueue { way.queue }
    private var begun = Data()
    /// Bytes of the body still to come (nil: the head is).
    private var left: Int64?
    /// The head of an answer came (to be read once it is over).
    public private(set) var answered = false
    /// The answer ends without the connection, and nothing came behind it.
    private var clean = false
    private var asked = false
    private var heardAt = ProcessInfo.processInfo.systemUptime

    /// Without a byte for `patience` seconds the way is lost: the download has the router to go on
    /// over. `keeps`: the connection stands for the next request once the whole answer came.
    public init(_ request: Data, over way: DirectConnection, keeps: Bool = false, patience: TimeInterval = 8, head: @escaping (HTTPHead) -> Bool,
                body: @escaping (Data) -> Bool, finish: @escaping (Error?) -> Void) {
        self.request = request; self.way = way; self.keeps = keeps; self.patience = patience
        self.head = head; self.body = body; self.finish = finish
    }

    public func start() {
        queue.async { [self] in
            guard finish != nil else { return }
            heard()
            connection.stateUpdateHandler = { [self] state in
                switch state {
                case .ready: ask()
                case .failed(let error): end(error)
                default: break
                }
            }
            if way.waits { way.waits = false; ask() } else { connection.start(queue: queue) }
            watch()
        }
    }
    private func ask() {
        guard !asked else { return }
        asked = true
        heard()
        connection.send(content: request, completion: .contentProcessed { [self] error in if let error { end(error) } })
        read()
    }
    public func cancel() { queue.async { [self] in end(CancellationError()) } }

    private func heard() { heardAt = ProcessInfo.processInfo.systemUptime }
    private func watch() {
        queue.asyncAfter(deadline: .now() + 1) { [self] in
            guard finish != nil else { return }
            if ProcessInfo.processInfo.systemUptime - heardAt > patience { end(URLError(.timedOut)) } else { watch() }
        }
    }
    private func end(_ error: Error?) {
        guard let finish else { return }
        self.finish = nil
        connection.stateUpdateHandler = nil
        if error == nil, keeps, clean, left == 0 { way.waits = true } else { connection.cancel() }
        finish(error)
    }
    private func read() {
        // Not a call for every packet: a file is written in blocks.
        connection.receive(minimumIncompleteLength: left.map { Int(min($0, 128 * 1024)) } ?? 1, maximumLength: 1 << 20) { [self] data, _, over, error in
            guard finish != nil else { return }
            do {
                if let data, !data.isEmpty {
                    heard()
                    guard try take(data) else { return end(nil) }
                }
                if left == 0 { end(nil) } else if let error { end(error) } else if over { end(URLError(.networkConnectionLost)) } else { read() }
            } catch { end(error) }
        }
    }
    /// false: the rest is not wanted.
    private func take(_ data: Data) throws -> Bool {
        guard let left else {
            begun.append(data)
            guard let (answer, start) = try HTTPHead.read(begun) else { return true }
            guard let length = answer.value("Content-Length").flatMap({ Int64($0) }), length >= 0 else { throw URLError(.badServerResponse) }
            self.left = length
            answered = true
            clean = answer.value("Connection")?.lowercased() != "close"
            let rest = Data(begun[start...])
            begun = Data()
            guard head(answer) else { return false }
            return rest.isEmpty ? true : try take(rest)
        }
        let part = data.prefix(Int(min(left, Int64(data.count))))
        if part.count < data.count { clean = false }
        self.left = left - Int64(part.count)
        return body(part)
    }
}

/// Finds the Mac's listener of the direct way.
public enum DirectSearch {
    /// TLS to the one certificate the pairing QR named, over Wi-Fi from device to device too.
    public static func parameters(pin: String) -> NWParameters {
        let tls = NWProtocolTLS.Options()
        sec_protocol_options_set_min_tls_protocol_version(tls.securityProtocolOptions, .TLSv12)
        sec_protocol_options_set_verify_block(tls.securityProtocolOptions, { _, trust, complete in
            let chain = SecTrustCopyCertificateChain(sec_trust_copy_ref(trust).takeRetainedValue()) as? [SecCertificate]
            let shown = chain?.first.map { SHA256.hash(data: SecCertificateCopyData($0) as Data).map { String(format: "%02x", $0) }.joined() }
            complete(shown == pin)
        }, DispatchQueue(label: "pudge.direct.certificate"))
        let tcp = NWProtocolTCP.Options()
        tcp.noDelay = true
        let parameters = NWParameters(tls: tls, tcp: tcp)
        parameters.includePeerToPeer = true
        return parameters
    }

    private final class Answer<Value>: @unchecked Sendable {
        private let lock = NSLock()
        private var continuation: CheckedContinuation<Value, Never>?
        init(_ continuation: CheckedContinuation<Value, Never>) { self.continuation = continuation }
        func give(_ value: Value) {
            let waiting = lock.withLock { () -> CheckedContinuation<Value, Never>? in
                defer { continuation = nil }
                return continuation
            }
            waiting?.resume(returning: value)
        }
    }

    /// The listener, once a connection to it stands (`seconds` for both); `note` says how it went.
    public static func find(_ offer: DirectOffer, parameters: NWParameters, within seconds: TimeInterval) async -> (end: NWEndpoint?, note: String) {
        let queue = DispatchQueue(label: "pudge.direct.search"), began = ProcessInfo.processInfo.systemUptime
        func after() -> String { String(format: "%.1f s", ProcessInfo.processInfo.systemUptime - began) }
        let nearby = NWParameters()
        nearby.includePeerToPeer = true
        let browser = NWBrowser(for: .bonjour(type: offer.type, domain: nil), using: nearby)
        defer { browser.cancel() }
        let (end, seen): (NWEndpoint?, String) = await withCheckedContinuation { continuation in
            let answer = Answer(continuation)
            browser.browseResultsChangedHandler = { results, _ in
                for result in results {
                    guard case .service(let name, _, _, _) = result.endpoint, name == offer.name else { continue }
                    answer.give((result.endpoint, result.interfaces.map(\.name).joined(separator: ",")))
                }
            }
            browser.stateUpdateHandler = { state in
                if case .failed(let error) = state { answer.give((nil, "\(error)")) }
            }
            browser.start(queue: queue)
            queue.asyncAfter(deadline: .now() + seconds) { [weak browser] in answer.give((nil, "not around, \(browser.map { "\($0.state)" } ?? "-")")) }
        }
        guard let end else { return (nil, "\(seen) after \(after())") }
        let connection = NWConnection(to: end, using: parameters)
        defer { connection.cancel() }
        let left = max(2, seconds - (ProcessInfo.processInfo.systemUptime - began))
        let problem: String? = await withCheckedContinuation { continuation in
            let answer = Answer(continuation)
            connection.stateUpdateHandler = { state in
                switch state {
                case .ready: answer.give(nil)
                case .failed(let error): answer.give("\(error)")
                default: break
                }
            }
            connection.start(queue: queue)
            queue.asyncAfter(deadline: .now() + left) { [weak connection] in answer.give("no connection, \(connection.map { "\($0.state)" } ?? "-")") }
        }
        return problem.map { (nil, "seen on \(seen), \($0) after \(after())") } ?? (end, "found on \(seen) after \(after())")
    }
}
#endif
