import XCTest
#if canImport(Network)
import Network
#endif
@testable import PudgeCore

/// Files straight from the Mac's Wi-Fi to this device's (DirectWay, HTTPHead, DirectRequest).
final class DirectLinkTests: XCTestCase {
    private let megabyte: Int64 = 1_000_000

    func testASlowRouterSendsALongDownloadLookingForTheDirectWay() {
        var way = DirectWay()
        XCTAssertFalse(way.looks(left: 700 * megabyte, now: 100), "nothing is known of the router yet")
        way.router(bytes: 3 * megabyte, seconds: 2)
        XCTAssertFalse(way.looks(left: 700 * megabyte, now: 102), "two seconds say too little")
        way.router(bytes: 6 * megabyte, seconds: 4)
        XCTAssertEqual(way.routerSpeed, 1_500_000)
        XCTAssertTrue(way.looks(left: 700 * megabyte, now: 104))
        XCTAssertFalse(way.looks(left: 20 * megabyte, now: 104), "over before the change of way pays")
        way.router(bytes: 0, seconds: 30)
        XCTAssertEqual(way.routerSpeed, 1_500_000, "a Mac that is away says nothing about the router")
        way.router(bytes: 60 * megabyte, seconds: 5)
        XCTAssertFalse(way.looks(left: 700 * megabyte, now: 105), "a fast router is left alone")
    }

    func testALostWayIsLookedForAgain() {
        var way = DirectWay()
        way.router(bytes: 6 * megabyte, seconds: 4)
        let left = 700 * megabyte
        var now = 100.0
        func pauses(_ expected: [Double], _ end: (inout DirectWay, Double) -> Void) {
            for pause in expected {
                end(&way, now)
                XCTAssertFalse(way.looks(left: left, now: now + pause - 1))
                XCTAssertTrue(way.looks(left: left, now: now + pause))
                now += pause
            }
        }
        pauses([20, 40, 80, 160, 160]) { $0.lost(now: $1, inFront: false) }
        // In front the device may be on its way to the Mac.
        pauses([5, 5, 5]) { $0.lost(now: $1, inFront: true) }
        // It gave more than the router: lost after that, it is looked for again soon.
        XCTAssertTrue(way.keeps(speed: 12_000_000))
        pauses([20]) { $0.lost(now: $1, inFront: false) }
        // No faster than the router: changing back and forth would cost more than it gives.
        pauses([60, 120, 240, 480, 600, 600]) { $0.slower(now: $1) }
        way.slower(now: now)
        way.again()
        XCTAssertTrue(way.looks(left: left, now: now))
    }

    func testAWayThatWorkedIsLookedForAtOnceTheNextTime() {
        var way = DirectWay()
        XCTAssertTrue(way.keeps(speed: 30_000_000))
        XCTAssertTrue(way.works)
        // Pudge started again: nothing is known of the router yet, but the way was there.
        way = DirectWay(works: way.works)
        XCTAssertTrue(way.looks(left: 700 * megabyte, now: 1))
        // The device was locked: the Mac may still be beside it.
        way.lost(now: 1, inFront: true)
        way.notFound(now: 1, inFront: false)
        XCTAssertTrue(way.works)
        way.notFound(now: 100, inFront: true)
        XCTAssertFalse(way.works, "in use and not found: another room")
        XCTAssertFalse(way.looks(left: 700 * megabyte, now: 200))
    }

    func testTheDirectWayIsKeptOnlyWhileItIsFaster() {
        var way = DirectWay()
        way.router(bytes: 6 * megabyte, seconds: 4)
        XCTAssertTrue(way.keeps(speed: 2_000_000))
        XCTAssertFalse(way.keeps(speed: 1_500_000))
        XCTAssertFalse(way.keeps(speed: 0))
    }

    func testTheHeadOfAnAnswer() throws {
        let text = "HTTP/1.1 206 Partial Content\r\nContent-Length: 5\r\ncontent-range: bytes 5-9/10\r\nETag: \"ab:cd\"\r\n\r\nhello"
        let data = Data(text.utf8)
        for cut in [0, 10, 60, data.count - 7] { XCTAssertNil(try HTTPHead.read(data.prefix(cut)), "\(cut) bytes are no whole head") }
        let (head, body) = try XCTUnwrap(try HTTPHead.read(data))
        XCTAssertEqual(head.status, 206)
        XCTAssertEqual(head.value("content-length"), "5")
        XCTAssertEqual(head.value("Content-Range"), "bytes 5-9/10")
        XCTAssertEqual(head.value("ETag"), "\"ab:cd\"")
        XCTAssertEqual(String(decoding: data[body...], as: UTF8.self), "hello")
        // Also of a part of a larger buffer (its indices do not begin at 0).
        let moved = (Data("xx".utf8) + data).dropFirst(2)
        XCTAssertEqual(try HTTPHead.read(moved).map { String(decoding: moved[$0.body...], as: UTF8.self) }, "hello")
        for wrong in ["SSH-2.0-x\r\n\r\n", "HTTP/1.1\r\n\r\n", "HTTP/1.1 200 OK\r\nno colon\r\n\r\n", String(repeating: "x", count: 70_000)] {
            XCTAssertThrowsError(try HTTPHead.read(Data(wrong.utf8)))
        }
    }

    func testTheRequestAsBytes() throws {
        var request = URLRequest(url: try XCTUnwrap(URL(string: "https://192.168.0.5:8766/api/v2/resources/a%20b/content?sha256=ab")))
        request.setValue("Bearer secret", forHTTPHeaderField: "Authorization")
        request.setValue("bytes=5-", forHTTPHeaderField: "Range")
        XCTAssertEqual(String(decoding: try HTTPHead.bytes(of: request), as: UTF8.self),
                       "GET /api/v2/resources/a%20b/content?sha256=ab HTTP/1.1\r\nHost: 192.168.0.5\r\n"
                       + "Authorization: Bearer secret\r\nRange: bytes=5-\r\nConnection: close\r\n\r\n")
        XCTAssertFalse(String(decoding: try HTTPHead.bytes(of: request, keeps: true), as: UTF8.self).contains("Connection"))
    }

    #if canImport(Network)
    /// A server on this computer that sends `parts`, one after another, and then closes (or stays silent).
    private func server(_ parts: [Data], closes: Bool = true) throws -> (NWListener, NWConnection) {
        let listener = try NWListener(using: .tcp, on: .any), queue = DispatchQueue(label: "test.server")
        listener.newConnectionHandler = { connection in
            connection.start(queue: queue)
            connection.receive(minimumIncompleteLength: 1, maximumLength: 4096) { _, _, _, _ in
                func send(_ index: Int) {
                    guard index < parts.count else {
                        if closes { connection.send(content: nil, contentContext: .finalMessage, isComplete: true, completion: .idempotent) }
                        return
                    }
                    connection.send(content: parts[index], completion: .contentProcessed { _ in
                        queue.asyncAfter(deadline: .now() + 0.02) { send(index + 1) }
                    })
                }
                send(0)
            }
        }
        let ready = expectation(description: "listening")
        listener.stateUpdateHandler = { if case .ready = $0 { ready.fulfill() } }
        listener.start(queue: queue)
        wait(for: [ready], timeout: 5)
        return (listener, NWConnection(host: "127.0.0.1", port: try XCTUnwrap(listener.port), using: .tcp))
    }
    private final class Seen: @unchecked Sendable { var status = 0; var body = Data(); var error: Error? }
    private func answer(_ parts: [Data], closes: Bool = true, wanted: Bool = true, patience: TimeInterval = 8,
                        cancelled: Bool = false) throws -> Seen {
        let (listener, connection) = try server(parts, closes: closes)
        defer { listener.cancel() }
        let seen = Seen(), over = expectation(description: "over")
        let request = DirectRequest(Data("GET / HTTP/1.1\r\n\r\n".utf8), over: DirectConnection(connection), patience: patience,
                                    head: { seen.status = $0.status; return wanted }, body: { seen.body += $0; return true },
                                    finish: { seen.error = $0; over.fulfill() })
        request.start()
        if cancelled { request.cancel(); request.cancel() }
        wait(for: [over], timeout: 20)
        return seen
    }

    func testAFileOverAConnectionOfItsOwn() throws {
        let content = Data((0..<900_000).map { UInt8(truncatingIfNeeded: $0 &* 31 &+ $0 / 251) })
        let head = Data("HTTP/1.1 200 OK\r\nContent-Length: 900000\r\n\r\n".utf8)
        // The head comes in two pieces, the second with the first bytes of the file; what follows the file is not its.
        let seen = try answer([head.prefix(20), head.dropFirst(20) + content.prefix(7), content.dropFirst(7).prefix(500_000),
                               content.dropFirst(500_007) + Data("more".utf8)])
        XCTAssertNil(seen.error)
        XCTAssertEqual(seen.status, 200)
        XCTAssertEqual(seen.body, content)
    }

    func testARefusalHasNoBody() throws {
        let seen = try answer([Data("HTTP/1.1 409 Conflict\r\nContent-Length: 5\r\n\r\nerror".utf8)], wanted: false)
        XCTAssertNil(seen.error)
        XCTAssertEqual(seen.status, 409)
        XCTAssertTrue(seen.body.isEmpty)
    }

    func testACutConnectionKeepsWhatCame() throws {
        let seen = try answer([Data("HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nhello".utf8)])
        XCTAssertEqual((seen.error as? URLError)?.code, .networkConnectionLost)
        XCTAssertEqual(String(decoding: seen.body, as: UTF8.self), "hello")
    }

    func testSilenceEndsIt() throws {
        let seen = try answer([Data("HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nhello".utf8)], closes: false, patience: 1)
        XCTAssertEqual((seen.error as? URLError)?.code, .timedOut)
    }

    /// Asks a server that answers every request on a connection with the next of `answers`.
    private func several(_ answers: [String]) throws -> (bodies: [String], failed: Int, connections: Int, stands: Bool) {
        final class Count: @unchecked Sendable { var connections = 0; var requests = 0 }
        let listener = try NWListener(using: .tcp, on: .any), queue = DispatchQueue(label: "test.server"), count = Count()
        listener.newConnectionHandler = { connection in
            count.connections += 1
            connection.start(queue: queue)
            func next() {
                connection.receive(minimumIncompleteLength: 1, maximumLength: 4096) { data, _, over, _ in
                    guard data != nil, !over, count.requests < answers.count else { return connection.cancel() }
                    count.requests += 1
                    connection.send(content: Data(answers[count.requests - 1].utf8), completion: .contentProcessed { _ in next() })
                }
            }
            next()
        }
        let ready = expectation(description: "listening")
        listener.stateUpdateHandler = { if case .ready = $0 { ready.fulfill() } }
        listener.start(queue: queue)
        wait(for: [ready], timeout: 5)
        defer { listener.cancel() }
        var way: DirectConnection?, bodies: [String] = [], failed = 0
        for _ in answers {
            if way?.stands != true { way = DirectConnection(NWConnection(host: "127.0.0.1", port: try XCTUnwrap(listener.port), using: .tcp)) }
            let seen = Seen(), over = expectation(description: "over")
            DirectRequest(Data("GET / HTTP/1.1\r\n\r\n".utf8), over: try XCTUnwrap(way), keeps: true, head: { seen.status = $0.status; return true },
                          body: { seen.body += $0; return true }, finish: { seen.error = $0; over.fulfill() }).start()
            wait(for: [over], timeout: 20)
            bodies.append(String(decoding: seen.body, as: UTF8.self))
            if seen.error != nil { failed += 1 }
        }
        let stands = way?.stands == true
        way?.close()
        return (bodies, failed, queue.sync { count.connections }, stands)
    }

    func testTheFilesOfABookComeOverOneConnection() throws {
        let answers = ["one", "two", "", "three"].map { "HTTP/1.1 200 OK\r\nContent-Length: \($0.count)\r\n\r\n\($0)" }
        let seen = try several(answers)
        XCTAssertEqual(seen.bodies, ["one", "two", "", "three"])
        XCTAssertEqual(seen.failed, 0)
        XCTAssertEqual(seen.connections, 1)
        XCTAssertTrue(seen.stands)
    }

    func testAConnectionTheMacEndsIsNotUsedAgain() throws {
        let closed = "HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 3\r\n\r\none"
        let more = "HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\ntwo and what is not its"
        let seen = try several([closed, more, "HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nthree"])
        XCTAssertEqual(seen.bodies, ["one", "two", "three"])
        XCTAssertEqual(seen.connections, 3)
    }

    func testCancelledOnce() throws {
        XCTAssertTrue(try answer([], closes: false, cancelled: true).error is CancellationError)
    }
    #endif
}
