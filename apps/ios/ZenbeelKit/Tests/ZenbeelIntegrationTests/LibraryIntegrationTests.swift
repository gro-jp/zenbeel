// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

@Suite("Real server integration") struct LibraryIntegrationTests {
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
