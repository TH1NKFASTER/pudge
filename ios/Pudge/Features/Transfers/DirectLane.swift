import Combine
import Foundation
import Network
import PudgeCore

/// The way from the Mac's Wi-Fi straight to this device's, past the router (PudgeCore DirectWay),
/// for every kind of download: the Mac's listener there while it is sure to be open, the one
/// search for it, and what is said under a running download.
@MainActor
final class DirectLane: ObservableObject {
    typealias End = NWEndpoint
    private unowned let app: PudgeModel
    private var way = DirectWay(works: UserDefaults.standard.bool(forKey: "pudge.directWorks")) {
        didSet { if way.works != oldValue.works { UserDefaults.standard.set(way.works, forKey: "pudge.directWorks") } }
    }
    private var end: (end: NWEndpoint, server: String, until: TimeInterval)?
    private var search: Task<Bool, Never>?
    /// Said under the running download.
    @Published private(set) var shown = DownloadWay.router
    /// Pudge is in front (a locked device leaves this way; with another app in front it stays).
    var inFront = true { didSet { if inFront { way.again() } } }
    init(app: PudgeModel) { self.app = app }

    private var now: TimeInterval { ProcessInfo.processInfo.systemUptime }
    /// It gave more than the router the last time.
    var works: Bool { way.works }
    func uses(_ client: MacConnection) -> Bool {
        app.macSupports("direct-link") && app.macConnection?.mac.serverId == client.mac.serverId
            && UserDefaults.standard.object(forKey: "pudge.directWay") as? Bool ?? true
    }
    func open(_ client: MacConnection) -> NWEndpoint? {
        guard let end, end.server == client.mac.serverId, end.until > now, uses(client) else { return nil }
        return end.end
    }

    /// It is open; or it gave more before, and is looked for now or worth that for `left` bytes.
    func mayBring(_ left: Int64, _ client: MacConnection) -> Bool {
        open(client) != nil || (uses(client) && works && (search != nil || way.looks(left: left, now: now)))
    }

    /// `bytes` came over the router in the first `seconds` of a download or since, `left` are to
    /// come: whether the Mac is looked for past it now.
    func looks(bytes: Int64, seconds: TimeInterval, left: Int64, _ client: MacConnection) -> Bool {
        way.router(bytes: bytes, seconds: seconds)
        if way.routerSpeed >= DirectWay.fastEnough || !uses(client) { shown = .router }
        return uses(client) && way.looks(left: left, now: now)
    }
    /// A download begins this way, or over the router.
    func begins(direct: Bool) {
        if direct { shown = .direct } else if shown == .direct { shown = .router }
    }
    /// The Mac's listener was used until now: it stays open a while.
    func used() { end?.until = now + DirectWay.stays }
    /// Too far away, or the screen was locked: over the router again at once.
    func lost() { end = nil; way.lost(now: now, inFront: inFront); shown = .outOfReach }

    /// Returns once a download past the router gives no more than the router did (it goes on over
    /// that), or is over. `bytes`: what is here of it.
    func slowsDown(bytes: () -> Int64, goesOn: () -> Bool) async -> Bool {
        var at = now, had = bytes(), slow = 0, told = false
        while goesOn() {
            try? await Task.sleep(for: .seconds(5))
            guard goesOn() else { return false }
            let time = now, have = bytes(), speed = Double(have - had) / max(1, time - at)
            at = time; had = have
            slow = way.keeps(speed: speed) ? 0 : slow + 1
            if !told || slow > 0 {
                AppLog.write("transfer", String(format: "%.1f MB/s past the router, %.1f over it", speed / 1_000_000, way.routerSpeed / 1_000_000))
                told = true
            }
            guard slow > 1 else { continue }
            end = nil
            way.slower(now: time)
            shown = .outOfReach
            return true
        }
        return false
    }

    /// Whether the Mac answers past the router now (one search for all downloads).
    func find(_ client: MacConnection) async -> Bool {
        if let search { return await search.value }
        AppLog.write("transfer", String(format: "%.1f MB/s over the router: looking for a way past it", way.routerSpeed / 1_000_000))
        let search = Task { () -> Bool in
            defer { self.search = nil }
            struct Nothing: Encodable {}
            var found: NWEndpoint?, note = "the Mac did not open one"
            do {
                let offer = try await client.post("/api/v2/direct", value: Nothing(), as: DirectOffer.self)
                (found, note) = await DirectSearch.find(offer, parameters: DirectSearch.parameters(pin: client.mac.certificateSHA256), within: 15)
                if found == nil { shown = .outOfReach }
            } catch { note += ": \(error.localizedDescription)" }
            AppLog.write("transfer", "the way past the router: " + note)
            end = found.map { ($0, client.mac.serverId, now + DirectWay.stays) }
            if found == nil { way.notFound(now: now, inFront: inFront) }
            return found != nil
        }
        self.search = search
        return await search.value
    }

    /// The connection of files that come one after another (DirectConnection).
    final class Line {
        fileprivate var way: DirectConnection?
        func close() { way?.close(); way = nil }
    }

    /// One request over it; its bytes go into `writer`. `started` gets it (to cancel it). On a `line`
    /// the connection of the request before takes it.
    func request(_ request: URLRequest, to end: NWEndpoint, _ client: MacConnection, line: Line? = nil, writer: PartialFileWriter,
                 started: (DirectRequest) -> Void) async throws -> Result<Void, Error> {
        let asked = try HTTPHead.bytes(of: request, keeps: line != nil)
        while true {
            let standing = line?.way.flatMap { $0.stands ? $0 : nil }
            let way = standing ?? DirectConnection(NWConnection(to: end, using: DirectSearch.parameters(pin: client.mac.certificateSHA256)))
            line?.way = way
            var asking: DirectRequest?
            let result: Result<Void, Error> = await withCheckedContinuation { continuation in
                let running = DirectRequest(asked, over: way, keeps: line != nil,
                                            head: { writer.begin(status: $0.status, contentRange: $0.value("Content-Range")) },
                                            body: { writer.write($0) },
                                            finish: { error in continuation.resume(returning: writer.end(error).map { .failure($0) } ?? .success(())) })
                asking = running
                started(running)
                running.start()
            }
            used()
            // The Mac had just closed the one that stood: over a new one. After a silence the way itself is gone.
            if case .failure(let error) = result, standing != nil, asking?.answered == false,
               !(error is CancellationError), (error as? URLError)?.code != .timedOut { continue }
            return result
        }
    }
}
