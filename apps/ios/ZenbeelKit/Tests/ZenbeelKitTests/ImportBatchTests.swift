// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

private actor ImportTransport: HTTPTransport {
    var requests: [URLRequest] = []
    var files: [URLRequest] { requests.filter { $0.url?.path == "/api/v1/files" } }
    func send(_ request: URLRequest) async throws -> HTTPResult {
        requests.append(request)
        switch request.url?.path {
        case "/api/v1/session": return HTTPResult(status: 200, data: Data("{\"csrf\":\"token\",\"mode\":\"local\",\"capabilities\":[\"upload-idempotency-v1\"]}".utf8))
        case "/api/v1/rum": return HTTPResult(status: 202, data: Data())
        default: throw URLError(.networkConnectionLost)
        }
    }
}

@MainActor private final class MutableImportSource {
    var fail = true
    var bytes = Data([0, 7, 9])
}

@Suite("Sequential document selection") @MainActor struct ImportBatchTests {
    private let folder = LibraryItem(id: "a1111111-1111-4111-8111-111111111111", parentID: nil, name: "Receipts", kind: "folder", byteSize: 0, trashedAt: nil)
    private func root() -> URL { FileManager.default.temporaryDirectory.appendingPathComponent("zenbeel-import-\(UUID().uuidString)") }
    private func store(_ root: URL) -> FileUploadQueue { FileUploadQueue(directory: root, cipher: EnvelopeUploadCipher(keyProvider: QueueTestMaster())) }

    @Test func readerBoundsActualBytesAndReportsUnavailableSources() throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let source = directory.appendingPathComponent("original.bin")
        try Data([0, 1, 255]).write(to: source)
        let file = try ImportFile.read(source)
        #expect(file.name == "original.bin" && file.bytes == Data([0, 1, 255]))
        try Data(count: InputRules.maxBytes).write(to: source)
        #expect(try ImportFile.read(source).bytes.count == InputRules.maxBytes)
        let handle = try FileHandle(forWritingTo: source)
        try handle.seekToEnd(); try handle.write(contentsOf: Data([1])); try handle.close()
        #expect(throws: ClientError.self) { try ImportFile.read(source) }
        try FileManager.default.removeItem(at: source)
        #expect(throws: (any Error).self) { try ImportFile.read(source) }
    }

    @Test func selectionLoadsOneOriginalAtATimeAndSkipCancelNeverSend() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let transport = ImportTransport(); let api = try LibraryClient(address: "http://127.0.0.1:7140", transport: transport)
        let transfers = TransferSession(store: store(directory)); _ = await transfers.recover()
        var selected = ["a", "b", "c"]; var opened: [String] = []
        let batch = try ImportBatch(sources: selected, client: api, transfers: transfers, folder: folder.id, folders: [folder]) { source in
            opened.append(source); return ImportFile(name: "\(source).txt", bytes: Data([1, 2, 3]))
        }
        selected.removeAll()
        #expect(opened.isEmpty && batch.remaining == 3)
        #expect(await batch.review()); #expect(await batch.review())
        #expect(opened == ["a"]); #expect(batch.draft?.folder == folder.id)
        #expect(await batch.skip()); #expect(opened == ["a", "b"])
        #expect(batch.position == 2 && batch.remaining == 2)
        #expect(batch.cancel()); #expect(!batch.hasRemaining && batch.draft == nil)
        #expect(await batch.review() == false); #expect(await transport.files.isEmpty)
    }

    @Test func invalidSelectionsAreRejectedBeforeOpeningAnySource() throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let api = try LibraryClient(address: "http://127.0.0.1:7140", transport: ImportTransport())
        let transfers = TransferSession(store: store(directory))
        for sources in [[], ["a", "a"], (1...6).map(String.init)] {
            #expect(throws: ClientError.self) {
                try ImportBatch(sources: sources, client: api, transfers: transfers) { _ in throw URLError(.badURL) }
            }
        }
        #expect(try ImportBatch(sources: Array(1...5), client: api, transfers: transfers) { _ in ImportFile(name: "x", bytes: Data()) }.total == 5)
    }

    @Test func unreadableSourceStaysSelectedForRetryOrSkip() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let transport = ImportTransport(); let api = try LibraryClient(address: "http://127.0.0.1:7140", transport: transport)
        let transfers = TransferSession(store: store(directory)); _ = await transfers.recover()
        let sourceState = MutableImportSource(); var opened: [String] = []
        let batch = try ImportBatch(sources: ["bad", "good"], client: api, transfers: transfers) { source in
            opened.append(source); if sourceState.fail { throw URLError(.noPermissionsToReadFile) }
            return ImportFile(name: "\(source).txt", bytes: Data([9]))
        }
        #expect(await batch.review() == false); #expect(batch.position == 1 && batch.error != nil)
        #expect(batch.draft == nil && batch.remaining == 2)
        sourceState.fail = false; #expect(await batch.review()); #expect(opened == ["bad", "bad"])
        #expect(await batch.skip()); #expect(batch.draft?.name == "good.txt")
        #expect(batch.cancel()); #expect(await transport.files.isEmpty)
    }

    @Test func saveHandsOffExactReviewedBytesAndCancelKeepsAcceptedCopies() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let transport = ImportTransport(); let api = try LibraryClient(address: "http://127.0.0.1:7140", transport: transport)
        let queue = store(directory); let transfers = TransferSession(store: queue); _ = await transfers.recover()
        let sourceState = MutableImportSource()
        let batch = try ImportBatch(sources: ["first", "second", "third"], client: api, transfers: transfers, folder: folder.id, folders: [folder]) { source in
            ImportFile(name: "\(source).txt", bytes: sourceState.bytes)
        }
        _ = await batch.review(); sourceState.bytes = Data([4, 4, 4])
        #expect(await batch.save(name: "bad/name", folder: folder.id) == false); #expect(batch.position == 1)
        #expect(await transport.files.isEmpty); #expect(batch.draft?.name == "first.txt")
        #expect(await batch.save(name: "renamed.txt", folder: folder.id)); #expect(batch.draft?.name == "second.txt")
        let entry = try #require(await queue.list().first)
        let first = try #require(await queue.load(entry.key))
        #expect(first.request.name == "renamed.txt" && first.request.folder == folder.id)
        #expect(try first.request.body().range(of: Data([0, 7, 9])) != nil)
        #expect(await batch.save(name: "second.txt", folder: nil)); #expect(try await queue.list().count == 2)
        #expect(await transport.files.count == 1)
        #expect(batch.cancel()); #expect(try await queue.list().count == 2)
        let reopened = TransferSession(store: queue); _ = await reopened.recover()
        #expect(reopened.pendingCount == 2); #expect(await transport.files.count == 1)
        #expect(reopened.items.first?.entry.requestID == first.request.id)
    }

    @Test func fullQueuePausesRemainingSelectionWithoutReadingOrDroppingIt() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let transport = ImportTransport(); let api = try LibraryClient(address: "http://127.0.0.1:7140", transport: transport)
        let queue = store(directory)
        for index in 0..<4 { _ = try await queue.save(RetainedUpload(workspace: api.workspace, destination: "All files", request: UploadRequest(name: "old-\(index)", bytes: Data([1])))) }
        let transfers = TransferSession(store: queue); _ = await transfers.recover(); var opened: [String] = []
        let batch = try ImportBatch(sources: ["a", "b"], client: api, transfers: transfers) { source in
            opened.append(source); return ImportFile(name: source, bytes: Data([8]))
        }
        _ = await batch.review(); #expect(await batch.save(name: "a", folder: nil))
        #expect(opened == ["a"] && batch.remaining == 1 && batch.draft == nil && batch.error != nil)
        #expect(await batch.review() == false); #expect(opened == ["a"])
        _ = await transfers.discard(transfers.items.first?.id)
        #expect(await batch.review()); #expect(opened == ["a", "b"])
        #expect(await transport.files.isEmpty)
    }

    @Test func byteCapacityRejectionKeepsReviewAndOversizedSourcesCanBeSkipped() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let transport = ImportTransport(); let api = try LibraryClient(address: "http://127.0.0.1:7140", transport: transport)
        let queue = store(directory)
        for size in [InputRules.maxBytes, InputRules.maxBytes - 1] {
            _ = try await queue.save(RetainedUpload(workspace: api.workspace, destination: "All files", request: UploadRequest(name: "old-\(size)", bytes: Data(count: size))))
        }
        let transfers = TransferSession(store: queue); _ = await transfers.recover()
        let batch = try ImportBatch(sources: ["too-big", "two-bytes"], client: api, transfers: transfers) { source in
            ImportFile(name: source, bytes: Data(count: source == "too-big" ? InputRules.maxBytes + 1 : 2))
        }
        #expect(await batch.review() == false); #expect(batch.remaining == 2)
        #expect(await batch.skip()); #expect(await batch.save(name: "two-bytes", folder: nil) == false)
        #expect(batch.remaining == 1 && batch.draft?.size == 2); #expect(try await queue.list().count == 2)
        #expect(await transport.files.isEmpty)
    }

    @Test func aBusyReadCannotBeSkippedCancelledOrStartedTwice() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let api = try LibraryClient(address: "http://127.0.0.1:7140", transport: ImportTransport())
        let transfers = TransferSession(store: store(directory)); _ = await transfers.recover()
        var release: CheckedContinuation<Void, Never>?; var reads = 0
        let batch = try ImportBatch(sources: ["a", "b"], client: api, transfers: transfers) { source in
            reads += 1; await withCheckedContinuation { release = $0 }
            return ImportFile(name: source, bytes: Data())
        }
        let reading = Task { await batch.review() }
        while release == nil { await Task.yield() }
        #expect(!batch.cancel()); #expect(await batch.skip() == false); #expect(await batch.review() == false)
        release?.resume(); #expect(await reading.value); #expect(reads == 1)
        #expect(batch.remaining == 2 && batch.draft?.name == "a")
    }

    @Test func reviewEditsSurvivePauseAndStaleViewsCannotEditTheNextFile() async throws {
        let directory = root(); defer { try? FileManager.default.removeItem(at: directory) }
        let transport = ImportTransport(); let api = try LibraryClient(address: "http://127.0.0.1:7140", transport: transport)
        let transfers = TransferSession(store: store(directory)); _ = await transfers.recover()
        let batch = try ImportBatch(sources: ["a", "b"], client: api, transfers: transfers, folders: [folder]) { ImportFile(name: $0, bytes: Data([1])) }
        _ = await batch.review(); let first = try #require(batch.draft)
        #expect(try batch.edit(first, name: "renamed.txt", folder: folder.id))
        _ = await batch.review(); #expect(batch.reviewName == "renamed.txt" && batch.reviewFolder == folder.id)
        _ = await batch.skip(); #expect(try batch.edit(first, name: "stale.txt", folder: nil) == false)
        #expect(batch.reviewName == "b" && batch.reviewFolder == nil)
        #expect(await transport.files.isEmpty)
    }
}
