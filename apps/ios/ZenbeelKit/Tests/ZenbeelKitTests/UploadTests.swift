// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

private let uploadName = "Private-家族.txt"
private let uploadFolder = "11111111-1111-4111-8111-111111111111"
private let uploadReceipt = HTTPResult(status: 200, data: Data("""
{"id":"22222222-2222-4222-8222-222222222222","parent_id":"\(uploadFolder)","name":"\(uploadName)","kind":"file","byte_size":5,"trashed_at":null}
""".utf8))

private actor UploadTransport: HTTPTransport {
    var requests: [URLRequest] = []
    var replies: [HTTPResult?]
    var capable = true
    var telemetryFails = false
    var block = false
    private var entered = false
    private var entryWaiter: CheckedContinuation<Void, Never>?
    private var release: CheckedContinuation<Void, Never>?
    init(_ replies: [HTTPResult?] = []) { self.replies = replies }
    func configure(capable: Bool = true, telemetryFails: Bool = false, block: Bool = false) {
        self.capable = capable; self.telemetryFails = telemetryFails; self.block = block
    }
    func waitForUpload() async { if !entered { await withCheckedContinuation { entryWaiter = $0 } } }
    func unblock() { block = false; release?.resume(); release = nil }
    var uploads: [URLRequest] { requests.filter { $0.url?.path == "/api/v1/files" } }
    func send(_ request: URLRequest) async throws -> HTTPResult {
        requests.append(request)
        switch request.url?.path {
        case "/api/v1/session":
            let capabilities = capable ? "[\"upload-idempotency-v1\"]" : "[]"
            return HTTPResult(status: 200, data: Data("{\"csrf\":\"token\",\"mode\":\"local\",\"capabilities\":\(capabilities)}".utf8))
        case "/api/v1/rum":
            if telemetryFails { throw URLError(.cannotConnectToHost) }
            return HTTPResult(status: 202, data: Data())
        case "/api/v1/files":
            entered = true; entryWaiter?.resume(); entryWaiter = nil
            if block { await withCheckedContinuation { release = $0 } }
            if !replies.isEmpty {
                guard let result = replies.removeFirst() else { throw URLError(.networkConnectionLost) }
                return result
            }
            return uploadReceipt
        default: throw URLError(.cannotConnectToHost)
        }
    }
}

@Suite("Retained native uploads") @MainActor struct UploadTests {
    private func request() throws -> UploadRequest { try UploadRequest(name: uploadName, bytes: Data([0, 1, 2, 3, 4]), folder: uploadFolder) }
    private func client(_ transport: UploadTransport) throws -> LibraryClient { try LibraryClient(address: "http://127.0.0.1:7140", transport: transport) }

    @Test func requestValidationRunsBeforeAnyBytesAreQueued() throws {
        #expect(try UploadRequest(name: " 家族.txt ", bytes: Data()).name == "家族.txt")
        _ = try UploadRequest(name: "limit.bin", bytes: Data(count: InputRules.maxBytes))
        #expect(throws: ClientError.self) { try UploadRequest(name: "large.bin", bytes: Data(count: InputRules.maxBytes + 1)) }
        #expect(throws: ClientError.self) { try UploadRequest(name: "bad/name", bytes: Data()) }
        #expect(throws: ClientError.self) { try UploadRequest(name: "ok", bytes: Data(), folder: "not-a-folder") }
        #expect(try request().id != request().id)
    }

    @Test func csrfRefreshAndExplicitRetryKeepOneImmutableRequest() async throws {
        let transport = UploadTransport([HTTPResult(status: 403, data: Data()), nil, uploadReceipt])
        let api = try client(transport)
        var source = Data([0, 1, 2, 3, 4])
        let draft = try UploadRequest(name: uploadName, bytes: source, folder: uploadFolder)
        let session = UploadSession(journal: RecoveryJournal())
        #expect(await session.submit(client: api, request: draft, destination: "Receipts") == false)
        #expect(session.state.phase == .failed)
        #expect(session.hasPending)
        #expect(await transport.uploads.count == 2)
        source[0] = 99
        #expect(await session.retry())
        #expect(session.state.phase == .saved)
        #expect(session.state.receipt?.name == uploadName)
        #expect(!session.hasPending)
        #expect(await session.retry() == false)
        let requests = await transport.uploads
        #expect(requests.count == 3)
        #expect(Set(requests.compactMap { $0.value(forHTTPHeaderField: "Idempotency-Key") }) == [draft.id])
        #expect(requests.allSatisfy { $0.httpBody == requests.first?.httpBody })
        #expect(requests.last?.httpBody?.range(of: Data([0, 1, 2, 3, 4])) != nil)
        for event in await transport.requests where event.url?.path == "/api/v1/rum" {
            let body = String(decoding: event.httpBody ?? Data(), as: UTF8.self)
            #expect(!body.contains(uploadName)); #expect(!body.contains(draft.id))
            #expect(event.value(forHTTPHeaderField: "Idempotency-Key") == nil)
        }
    }

    @Test func duplicateTapsCannotReplaceAnActiveOrFailedUploadOrItsWorkspace() async throws {
        let transport = UploadTransport([nil])
        await transport.configure(block: true)
        let api = try client(transport)
        let draft = try request()
        let session = UploadSession(journal: RecoveryJournal())
        let first = Task { await session.submit(client: api, request: draft, destination: "Receipts") }
        await transport.waitForUpload()
        #expect(session.state.phase == .uploading)
        let other = UploadTransport()
        #expect(await session.submit(client: try client(other), request: try request(), destination: "Another workspace") == false)
        #expect(await session.retry() == false)
        #expect(await session.discard() == false)
        await transport.unblock(); _ = await first.value
        #expect(await session.submit(client: try client(other), request: try request(), destination: "Another workspace") == false)
        #expect(await other.requests.isEmpty)
        #expect(session.state.destination == "Receipts")
        #expect(await session.discard())
        #expect(!session.hasPending); #expect(session.state.phase == .idle)
        #expect(await session.submit(client: try client(other), request: try request(), destination: "Another workspace"))
    }

    @Test func aSavedReceiptSurvivesRefreshAndTelemetryFailure() async throws {
        let transport = UploadTransport()
        await transport.configure(telemetryFails: true)
        let api = try client(transport)
        let session = UploadSession(journal: RecoveryJournal())
        #expect(await session.submit(client: api, request: try request()))
        await #expect(throws: ClientError.self) { try await api.library() }
        #expect(session.state.phase == .saved)
        #expect(await session.retry() == false); #expect(await session.discard() == false)
        #expect(await transport.uploads.count == 1)
        #expect(session.dismiss()); #expect(session.state.phase == .idle)
    }

    @Test func unsupportedServersCannotReceiveUploadsAndRetryRechecksAfterUpgrade() async throws {
        let transport = UploadTransport()
        await transport.configure(capable: false)
        let session = UploadSession(journal: RecoveryJournal())
        #expect(await session.submit(client: try client(transport), request: try request()) == false)
        #expect(await transport.uploads.isEmpty)
        #expect(session.state.message?.contains("v0.0.4") == true)
        await transport.configure(capable: true)
        #expect(await session.retry()); #expect(await transport.uploads.count == 1)
    }

    @Test func malformedSuccessResponsesStayPendingUntilAReceiptIsVerified() async throws {
        let transport = UploadTransport([HTTPResult(status: 200, data: Data("{}".utf8)), uploadReceipt])
        let session = UploadSession(journal: RecoveryJournal())
        #expect(await session.submit(client: try client(transport), request: try request()) == false)
        #expect(session.hasPending); #expect(await session.retry())
        let requests = await transport.uploads
        #expect(requests.count == 2)
        #expect(requests.first?.value(forHTTPHeaderField: "Idempotency-Key") == requests.last?.value(forHTTPHeaderField: "Idempotency-Key"))
    }
}
