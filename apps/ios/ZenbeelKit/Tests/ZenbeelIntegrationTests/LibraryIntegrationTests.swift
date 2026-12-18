// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

private actor IntegrationJournal: UploadJournal {
    private var bytes: Data?
    func load() async throws -> RetainedUpload? { try bytes.map(RetainedUpload.decode) }
    func save(_ upload: RetainedUpload) async throws { bytes = try upload.encode() }
    func clear(requestID: String?) async throws { bytes = nil }
}

private actor LostUploadTransport: HTTPTransport {
    private let network = SessionTransport()
    private var lost = false
    var keys: [String?] = []
    func send(_ request: URLRequest) async throws -> HTTPResult {
        let result = try await network.send(request)
        if request.url?.path == "/api/v1/files", result.status == 200 {
            keys.append(request.value(forHTTPHeaderField: "Idempotency-Key"))
            if !lost { lost = true; throw URLError(.networkConnectionLost) }
        }
        return result
    }
}

@Suite("Real server integration") struct LibraryIntegrationTests {
    @Test func textPreviewsPreserveOriginalsAndRespectTrash() async throws {
        let address = try #require(ProcessInfo.processInfo.environment["ZENBEEL_MOBILE_URL"])
        let client = try LibraryClient(address: address)
        let cases: [(Data, Int)] = [(Data(), 200), (Data("家族 🦀\r\n\t<em>literal</em>".utf8), 200),
                                   (Data([0, 255]), 415), (Data(repeating: 97, count: TextPreview.maxBytes + 1), 413)]
        for (bytes, status) in cases {
            let item = try await client.upload(name: "SwiftPreview-\(UUID().uuidString).txt", bytes: bytes)
            if status == 200 {
                let preview = try await client.preview(item.id)
                #expect(preview.id == item.id && preview.name == item.name && preview.byteSize == item.byteSize)
                #expect(Data(preview.text.utf8) == bytes)
            } else {
                do { _ = try await client.preview(item.id); Issue.record("Unsupported preview must fail") }
                catch ClientError.http(let received, _) { #expect(received == status) }
            }
            #expect(try await client.download(item.id) == bytes)
            try await client.trash(item.id)
            do { _ = try await client.preview(item.id); Issue.record("Trash must remain inaccessible") }
            catch ClientError.http(let received, _) { #expect(received == 404) }
        }
    }

    @Test @MainActor func lostResponseRetryKeepsOneFileAndItsOriginalReceipt() async throws {
        let address = try #require(ProcessInfo.processInfo.environment["ZENBEEL_MOBILE_URL"])
        let transport = LostUploadTransport()
        let client = try LibraryClient(address: address, transport: transport)
        let prefix = "SwiftRetry-\(UUID().uuidString)"
        try await client.createFolder(prefix)
        let folder = try #require(try await client.library().folders.first { $0.name == prefix })
        let bytes = Data([0, 255, 10, 42, 99])
        let request = try UploadRequest(name: prefix + ".bin", bytes: bytes, folder: folder.id)
        let session = UploadSession(journal: IntegrationJournal())
        #expect(await session.submit(client: client, request: request, destination: folder.name) == false)
        #expect(session.hasPending)
        let saved = try #require(try await client.library(folder: folder.id).items.first { $0.name == request.name })
        #expect(await session.retry())
        #expect(session.state.receipt == saved)
        #expect(await transport.keys == [request.id, request.id])
        #expect(try await client.library(folder: folder.id).items.count == 1)
        try await client.rename(saved.id, name: prefix + "-renamed.bin")
        #expect(try await client.upload(request: request) == saved)
        #expect(try await client.library(folder: folder.id).items.first?.name == prefix + "-renamed.bin")
        #expect(try await client.download(saved.id) == bytes)
        try await client.move(saved.id, folder: nil)
        try await client.trash(saved.id); try await client.trash(folder.id)
    }

    @Test func fileLifecycle() async throws {
        let address = try #require(ProcessInfo.processInfo.environment["ZENBEEL_MOBILE_URL"], "Integration server is required")
        let client = try LibraryClient(address: address)
        let prefix = "Swift-\(UUID().uuidString)"
        try await client.createFolder(prefix)
        let initial = try await client.library()
        let folder = try #require(initial.folders.first { $0.name == prefix })
        let bytes = Data([0, 255, 13, 10, 99])
        try await client.upload(name: prefix + ".bin", bytes: bytes, folder: nil)
        var library = try await client.library(search: prefix + ".bin")
        let file = try #require(library.items.first { $0.kind == "file" })
        #expect(try await client.download(file.id) == bytes)
        try await client.rename(file.id, name: prefix + "-renamed.bin")
        try await client.move(file.id, folder: folder.id)
        library = try await client.library(folder: folder.id)
        #expect(library.items.contains { $0.id == file.id && $0.name == prefix + "-renamed.bin" })
        try await client.trash(file.id)
        #expect(try await client.library(trash: true).items.contains { $0.id == file.id })
        try await client.restore(file.id)
        #expect(try await client.download(file.id) == bytes)
        await #expect(throws: ClientError.self) { try await client.trash(folder.id) }
        try await client.move(file.id, folder: nil)
        try await client.trash(file.id)
        try await client.trash(folder.id)
    }
}
