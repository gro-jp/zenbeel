// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

private let recoveryName = "Private-家族.txt"
private let recoveryFolder = "11111111-1111-4111-8111-111111111111"
actor RecoveryJournal: UploadJournal {
    var bytes: Data?
    var saves = 0
    private var failLoad = false
    private var failSave = false
    private var failClear = false
    private var failAfterSave = false
    func configure(failLoad: Bool = false, failSave: Bool = false, failClear: Bool = false, failAfterSave: Bool = false) {
        self.failLoad = failLoad; self.failSave = failSave; self.failClear = failClear; self.failAfterSave = failAfterSave
    }
    func setBytes(_ value: Data) { bytes = value }
    func load() async throws -> RetainedUpload? {
        if failLoad { throw ClientError.invalid("Key unavailable") }
        return try bytes.map(RetainedUpload.decode)
    }
    func save(_ upload: RetainedUpload) async throws {
        saves += 1
        if failSave { throw ClientError.invalid("Disk full") }
        let encoded = try upload.encode()
        guard bytes == nil || bytes == encoded else { throw ClientError.invalid("Occupied journal") }
        bytes = encoded
        if failAfterSave { throw ClientError.invalid("Directory sync failed") }
    }
    func clear(requestID: String?) async throws {
        if failClear { throw ClientError.invalid("Cannot remove retained copy") }
        if let requestID, let bytes {
            guard try RetainedUpload.decode(bytes).request.id == requestID else { throw ClientError.invalid("Another retained upload") }
        }
        bytes = nil
    }
}
private actor RecoveryTransport: HTTPTransport {
    private(set) var requests: [URLRequest] = []
    let failUpload: Bool
    let journal: RecoveryJournal?
    init(failUpload: Bool = false, journal: RecoveryJournal? = nil) { self.failUpload = failUpload; self.journal = journal }
    var uploads: [URLRequest] { requests.filter { $0.url?.path == "/api/v1/files" } }
    func actions(_ name: String) throws -> Int {
        try requests.filter { request in
            guard request.url?.path == "/api/v1/rum", let body = request.httpBody else { return false }
            return try JSONDecoder().decode([String: String].self, from: body)["action"] == name
        }.count
    }
    func send(_ request: URLRequest) async throws -> HTTPResult {
        requests.append(request)
        switch request.url?.path {
        case "/api/v1/session":
            return HTTPResult(status: 200, data: Data("{\"csrf\":\"token\",\"mode\":\"local\",\"capabilities\":[\"upload-idempotency-v1\"]}".utf8))
        case "/api/v1/rum": return HTTPResult(status: 202, data: Data())
        case "/api/v1/files":
            if let journal { #expect(await journal.bytes != nil, "Persist before the network attempt") }
            if failUpload { throw URLError(.networkConnectionLost) }
            return HTTPResult(status: 200, data: Data("""
            {"id":"22222222-2222-4222-8222-222222222222","parent_id":"\(recoveryFolder)","name":"\(recoveryName)","kind":"file","byte_size":4,"trashed_at":null}
            """.utf8))
        default: throw URLError(.badURL)
        }
    }
}

@Suite("Durable native upload recovery") @MainActor struct UploadRecoveryTests {
    private func request() throws -> UploadRequest {
        try UploadRequest(name: recoveryName, bytes: Data([0, 1, 2, 3]), folder: recoveryFolder)
    }
    private func retained(_ request: UploadRequest? = nil) throws -> RetainedUpload {
        try RetainedUpload(workspace: "http://127.0.0.1:7140", destination: "Receipts", request: request ?? self.request())
    }
    private func client(_ transport: RecoveryTransport) throws -> LibraryClient {
        try LibraryClient(address: "http://127.0.0.1:7140", transport: transport)
    }

    @Test func recordRoundTripRetainsIdentityExactBytesAndWorkspace() throws {
        var source = Data([0, 1, 2, 3])
        let original = try retained(UploadRequest(name: recoveryName, bytes: source, folder: recoveryFolder))
        source[0] = 99
        let recovered = try RetainedUpload.decode(original.encode())
        #expect(recovered.workspace == original.workspace)
        #expect(recovered.destination == "Receipts")
        #expect(recovered.request.id == original.request.id)
        #expect(recovered.request.name == original.request.name)
        #expect(recovered.request.folder == recoveryFolder)
        #expect(try recovered.request.body() == original.request.body())
        #expect(throws: ClientError.self) { try RetainedUpload(workspace: "https://example.com", destination: "Receipts", request: try request()) }
        #expect(throws: ClientError.self) { try RetainedUpload(workspace: "http://127.0.0.1:7140", destination: "bad/name", request: try request()) }
    }

    @Test func malformedTruncatedAndOversizedRecordsAreRejected() throws {
        let valid = try retained().encode()
        var wrongVersion = valid; wrongVersion[0] = 0
        for bytes in [Data(), Data(count: 12), wrongVersion, Data(valid.dropLast()), valid + Data([0])] {
            #expect(throws: ClientError.self) { try RetainedUpload.decode(bytes) }
        }
        let limit = try retained(UploadRequest(name: "limit.bin", bytes: Data(count: InputRules.maxBytes)))
        #expect(try RetainedUpload.decode(limit.encode()).request.size == InputRules.maxBytes)
        #expect(throws: ClientError.self) { try RetainedUpload.decode(Data(count: InputRules.maxBytes + 65536)) }
    }

    @Test func reopenRequiresExplicitRetryAndReusesTheOriginalRequestAndWorkspace() async throws {
        let journal = RecoveryJournal()
        let firstTransport = RecoveryTransport(failUpload: true, journal: journal)
        let draft = try request()
        let first = UploadSession(journal: journal)
        #expect(await first.submit(client: try client(firstTransport), request: draft, destination: "Receipts") == false)
        let stored = await journal.bytes
        let transport = RecoveryTransport()
        var opened: [String] = []
        let reopened = UploadSession(journal: journal) { address in
            opened.append(address)
            return try LibraryClient(address: address, transport: transport)
        }
        #expect(reopened.hasPending)
        #expect(await reopened.recover())
        #expect(opened == ["http://127.0.0.1:7140"])
        #expect(reopened.state.phase == .failed)
        #expect(reopened.state.workspace == "http://127.0.0.1:7140")
        #expect(await transport.uploads.isEmpty)
        #expect(await journal.bytes == stored)
        #expect(await reopened.submit(client: try LibraryClient(address: "http://127.0.0.1:7170", transport: transport), request: try request()) == false)
        #expect(await reopened.retry())
        let uploads = await transport.uploads
        #expect(uploads.count == 1)
        #expect(uploads.first?.value(forHTTPHeaderField: "Idempotency-Key") == draft.id)
        let firstUploads = await firstTransport.uploads
        #expect(uploads.first?.httpBody == firstUploads.first?.httpBody)
        #expect(await journal.bytes == nil)
        #expect(!reopened.hasPending)
    }

    @Test func aFailedDurabilityBarrierPreventsTransmissionAndRetryKeepsItsIdentity() async throws {
        let journal = RecoveryJournal()
        await journal.configure(failSave: true)
        let transport = RecoveryTransport(journal: journal)
        let draft = try request()
        let session = UploadSession(journal: journal)
        #expect(await session.submit(client: try client(transport), request: draft) == false)
        #expect(await transport.uploads.isEmpty)
        #expect(session.hasPending)
        await journal.configure()
        #expect(await session.retry())
        #expect(await transport.uploads.first?.value(forHTTPHeaderField: "Idempotency-Key") == draft.id)
        #expect(await journal.saves == 2)
    }

    @Test func anInterruptedCommitCanBeRecoveredWithoutReplacingTheRecord() async throws {
        let journal = RecoveryJournal()
        await journal.configure(failAfterSave: true)
        let transport = RecoveryTransport()
        let draft = try request()
        #expect(await UploadSession(journal: journal).submit(client: try client(transport), request: draft) == false)
        #expect(await transport.uploads.isEmpty)
        let stored = await journal.bytes
        let reopened = UploadSession(journal: journal) { try LibraryClient(address: $0, transport: transport) }
        #expect(await reopened.recover())
        #expect(await journal.bytes == stored)
        #expect(await reopened.retry())
        #expect(await transport.uploads.first?.value(forHTTPHeaderField: "Idempotency-Key") == draft.id)
        #expect(await journal.saves == 1)
    }

    @Test func unavailableRecoveryBlocksReplacementAndCanBeRetriedWithoutSending() async throws {
        let journal = RecoveryJournal()
        let original = try retained().encode()
        await journal.setBytes(original)
        await journal.configure(failLoad: true)
        let transport = RecoveryTransport()
        let session = UploadSession(journal: journal) { try LibraryClient(address: $0, transport: transport) }
        #expect(await session.recover() == false)
        #expect(session.state.phase == .blocked)
        #expect(session.hasPending)
        #expect(await session.submit(client: try client(transport), request: try request()) == false)
        #expect(await session.retry() == false)
        #expect(await journal.bytes == original)
        await journal.configure()
        #expect(await session.recover())
        #expect(session.state.phase == .failed)
        #expect(await transport.uploads.isEmpty)
    }

    @Test func aSavedReceiptRemainsSavedWhenLocalCleanupFails() async throws {
        let journal = RecoveryJournal()
        await journal.configure(failClear: true)
        let transport = RecoveryTransport()
        let session = UploadSession(journal: journal)
        #expect(await session.submit(client: try client(transport), request: try request()))
        #expect(session.state.phase == .saved)
        #expect(session.state.cleanupPending)
        #expect(session.hasPending)
        #expect(session.dismiss() == false)
        #expect(await session.retry() == false)
        #expect(await session.submit(client: try client(transport), request: try request()) == false)
        #expect(await session.cleanup() == false)
        #expect(try await transport.actions("upload_cleanup") == 1, "A failed cleanup action must be traced")
        await journal.configure()
        #expect(await session.cleanup())
        #expect(try await transport.actions("upload_cleanup") == 2)
        #expect(!session.hasPending)
        #expect(session.dismiss())
        #expect(await transport.uploads.count == 1)
        #expect(await journal.bytes == nil)
    }

    @Test func discardRequiresDurableLocalRemovalAndNeverDeletesAServerFile() async throws {
        let journal = RecoveryJournal()
        await journal.setBytes(try retained().encode())
        await journal.configure(failClear: true)
        let transport = RecoveryTransport()
        let session = UploadSession(journal: journal) { try LibraryClient(address: $0, transport: transport) }
        #expect(await session.recover())
        #expect(await session.discard() == false)
        #expect(try await transport.actions("upload_discard") == 1, "A failed discard action must be traced")
        #expect(session.hasPending)
        #expect(await journal.bytes != nil)
        await journal.configure()
        #expect(await session.discard())
        #expect(try await transport.actions("upload_discard") == 2)
        #expect(!session.hasPending)
        #expect(await journal.bytes == nil)
        #expect(await transport.uploads.isEmpty)
        #expect(await transport.requests.allSatisfy { $0.url?.path.hasPrefix("/items/") == false })
    }
}
