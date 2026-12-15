// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

private actor QueueTransport: HTTPTransport {
    var requests: [URLRequest] = []
    var expected: [String: UploadRequest] = [:]
    var fail = true
    func configure(_ uploads: [UploadRequest], fail: Bool) { expected = Dictionary(uniqueKeysWithValues: uploads.map { ($0.id, $0) }); self.fail = fail }
    var uploads: [URLRequest] { requests.filter { $0.url?.path == "/api/v1/files" } }
    func send(_ request: URLRequest) async throws -> HTTPResult {
        requests.append(request)
        switch request.url?.path {
        case "/api/v1/session": return HTTPResult(status: 200, data: Data("{\"csrf\":\"token\",\"mode\":\"local\",\"capabilities\":[\"upload-idempotency-v1\"]}".utf8))
        case "/api/v1/rum": return HTTPResult(status: 202, data: Data())
        case "/api/v1/files":
            if fail { throw URLError(.networkConnectionLost) }
            let upload = try #require(expected[request.value(forHTTPHeaderField: "Idempotency-Key") ?? ""])
            let value: [String: Any] = ["id": upload.id, "parent_id": upload.folder as Any? ?? NSNull(), "name": upload.name,
                "kind": "file", "byte_size": upload.size, "trashed_at": NSNull()]
            return HTTPResult(status: 200, data: try JSONSerialization.data(withJSONObject: value))
        default: throw URLError(.badURL)
        }
    }
}

private actor FailingQueue: UploadQueueStore {
    let base: FileUploadQueue
    var failSave = false
    var failBeforeSave = false
    var failClear = false
    init(_ base: FileUploadQueue) { self.base = base }
    func configure(save: Bool = false, clear: Bool = false, beforeSave: Bool = false) { failSave = save; failClear = clear; failBeforeSave = beforeSave }
    func list() async throws -> [QueueEntry] { try await base.list() }
    func load(_ key: String) async throws -> RetainedUpload? { try await base.load(key) }
    func save(_ upload: RetainedUpload) async throws -> QueueEntry {
        if failBeforeSave { throw ClientError.invalid("Storage unavailable") }
        let entry = try await base.save(upload)
        if failSave { throw QueueSaveFailure(key: entry.key, message: "Directory sync failed") }
        return entry
    }
    func clear(_ key: String, requestID: String?) async throws {
        if failClear { throw ClientError.invalid("Cannot remove retained copy") }
        try await base.clear(key, requestID: requestID)
    }
}

@Suite("Native transfer scheduling") @MainActor struct TransferSessionTests {
    private func request(_ name: String) throws -> UploadRequest { try UploadRequest(name: name, bytes: Data([0, 1, 2, 3])) }
    private func root() -> URL { FileManager.default.temporaryDirectory.appendingPathComponent("zenbeel-transfers-\(UUID().uuidString)") }
    private func store(_ root: URL) -> FileUploadQueue { FileUploadQueue(directory: root, cipher: EnvelopeUploadCipher(keyProvider: QueueTestMaster())) }
    private func client(_ transport: QueueTransport) throws -> LibraryClient { try LibraryClient(address: "http://127.0.0.1:7140", transport: transport) }

    @Test func moreFilesCanBeQueuedAndRestartWaitsForExplicitSequentialResume() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let transport = QueueTransport(); let api = try client(transport)
        let requests = try ["first.txt", "second.txt", "third.txt"].map(request)
        await transport.configure(requests, fail: true)
        let first = TransferSession(store: store(directory)) { _ in api }
        #expect(await first.submit(client: api, request: requests[0]) == false)
        #expect(first.canAdd)
        #expect(await first.submit(client: api, request: requests[1]))
        #expect(await first.submit(client: api, request: requests[2]))
        #expect(first.items.map { $0.state.phase } == [.failed, .queued, .queued])
        #expect(await transport.uploads.count == 1)
        let initialBody = await transport.uploads.first?.httpBody
        let reopened = TransferSession(store: store(directory)) { _ in api }
        #expect(await reopened.recover()); #expect(await transport.uploads.count == 1)
        #expect(reopened.items.map { $0.entry.requestID } == requests.map(\.id))
        await transport.configure(requests, fail: false)
        #expect(await reopened.resume())
        let sent = await transport.uploads
        #expect(sent.dropFirst().map { $0.value(forHTTPHeaderField: "Idempotency-Key") } == requests.map(\.id))
        #expect(sent[1].httpBody == initialBody)
        #expect(!reopened.hasPending)
        #expect(try await store(directory).list().isEmpty)
    }

    @Test func resumeStopsAfterAnUnconfirmedResultAndDoesNotSendLaterItems() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let queue = store(directory); let transport = QueueTransport(); let api = try client(transport)
        for name in ["first.txt", "second.txt"] { _ = try await queue.save(RetainedUpload(workspace: api.workspace, destination: "All files", request: request(name))) }
        let session = TransferSession(store: queue) { _ in api }
        #expect(await session.recover())
        #expect(await session.resume() == false)
        #expect(await transport.uploads.count == 1)
        #expect(try await queue.list().count == 2)
        #expect(session.hasPending)
    }

    @Test func partialPersistenceNeverSendsAndRetryUsesTheSameRecord() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let queue = FailingQueue(store(directory)); await queue.configure(save: true)
        let transport = QueueTransport(); let api = try client(transport); let upload = try request("exact.txt")
        await transport.configure([upload], fail: false)
        let session = TransferSession(store: queue) { _ in api }
        #expect(await session.submit(client: api, request: upload) == false)
        #expect(await transport.uploads.isEmpty); #expect(!session.canAdd)
        await queue.configure()
        #expect(await session.retry())
        #expect(await transport.uploads.first?.value(forHTTPHeaderField: "Idempotency-Key") == upload.id)
        #expect(try await queue.list().isEmpty)
    }

    @Test func confirmedSaveCleanupNeverUploadsAgainAndDiscardNeverDeletesServerData() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let queue = FailingQueue(store(directory)); await queue.configure(clear: true)
        let transport = QueueTransport(); let api = try client(transport); let upload = try request("saved.txt")
        await transport.configure([upload], fail: false)
        let session = TransferSession(store: queue) { _ in api }
        #expect(await session.submit(client: api, request: upload))
        #expect(session.state.phase == .saved && session.state.cleanupPending)
        #expect(await session.retry() == false)
        #expect(await session.cleanup() == false)
        await queue.configure(); #expect(await session.cleanup())
        #expect(await transport.uploads.count == 1)
        await transport.configure([upload], fail: true)
        #expect(await session.submit(client: api, request: try request("discard.txt")) == false)
        #expect(await session.discard())
        #expect(await transport.requests.allSatisfy { $0.url?.path.hasPrefix("/items/") == false })
        #expect(!session.hasPending)
    }

    @Test func resumeStopsForCleanupFailureAfterRetryingAnUnpublishedCopy() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let queue = FailingQueue(store(directory)); await queue.configure(beforeSave: true)
        let transport = QueueTransport(); let api = try client(transport); let upload = try request("retry-save.txt")
        await transport.configure([upload], fail: false)
        let session = TransferSession(store: queue) { _ in api }
        #expect(await session.submit(client: api, request: upload) == false)
        #expect(try await queue.list().isEmpty)
        await queue.configure(clear: true)
        #expect(await session.resume() == false)
        #expect(session.state.phase == .saved && session.state.cleanupPending)
        #expect(await transport.uploads.count == 1)
    }
}
