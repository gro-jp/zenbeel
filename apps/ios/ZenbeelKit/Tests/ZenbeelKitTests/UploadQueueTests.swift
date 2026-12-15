// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

struct QueueTestMaster: UploadKeyProvider {
    func masterKey(createIfMissing: Bool) throws -> Data { Data(repeating: 19, count: 32) }
}
private struct QueueFixture {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent("zenbeel-queue-\(UUID().uuidString)")
    func remove() { try? FileManager.default.removeItem(at: root) }
}

@Suite("Bounded encrypted upload queue") struct UploadQueueTests {
    private func cipher() -> EnvelopeUploadCipher { EnvelopeUploadCipher(keyProvider: QueueTestMaster()) }
    private func upload(_ name: String, size: Int = 8, workspace: String = "http://127.0.0.1:7140") throws -> RetainedUpload {
        try RetainedUpload(workspace: workspace, destination: "All files", request: UploadRequest(name: name, bytes: Data(repeating: 7, count: size)))
    }

    @Test func fiveEncryptedRecordsReopenInOrderAndSixthCannotReplaceAny() async throws {
        let fixture = QueueFixture(); defer { fixture.remove() }
        let queue = FileUploadQueue(directory: fixture.root, cipher: cipher())
        let requests = try (1...5).map { try upload("private-\($0).txt") }
        var entries: [QueueEntry] = []
        for request in requests { entries.append(try await queue.save(request)) }
        #expect(try await queue.list().map(\.requestID) == requests.map { $0.request.id })
        await #expect(throws: (any Error).self) { try await queue.save(upload("overflow.txt")) }
        let reopened = FileUploadQueue(directory: fixture.root, cipher: cipher())
        #expect(try await reopened.list() == entries)
        for (entry, request) in zip(entries, requests) {
            #expect(try await reopened.load(entry.key)?.encode() == request.encode())
            let encrypted = try Data(contentsOf: fixture.root.appendingPathComponent(entry.key).appendingPathComponent("pending.enc"))
            #expect(encrypted.range(of: Data("private-".utf8)) == nil)
        }
    }

    @Test func fiftyMiBLimitIsInclusiveAndWorkspaceCannotChange() async throws {
        let fixture = QueueFixture(); defer { fixture.remove() }
        let queue = FileUploadQueue(directory: fixture.root, cipher: cipher())
        for number in 1...2 { _ = try await queue.save(upload("limit-\(number).bin", size: InputRules.maxBytes)) }
        #expect(try await queue.list().reduce(0) { $0 + $1.size } == 50 * 1024 * 1024)
        await #expect(throws: (any Error).self) { try await queue.save(upload("one-byte.bin", size: 1)) }
        await #expect(throws: (any Error).self) { try await queue.save(upload("other.txt", workspace: "http://127.0.0.1:7170")) }
        #expect(try await queue.list().count == 2)
    }

    @Test func legacyRecordIsRecoveredWithoutRewritingItsCiphertextOrIdentity() async throws {
        let fixture = QueueFixture(); defer { fixture.remove() }
        let legacy = try upload("v007.txt")
        try await FileUploadJournal(directory: fixture.root, cipher: cipher()).save(legacy)
        let path = fixture.root.appendingPathComponent("pending.enc"); let original = try Data(contentsOf: path)
        let queue = FileUploadQueue(directory: fixture.root, cipher: cipher())
        let first = try #require(await queue.list().first)
        #expect(first.requestID == legacy.request.id)
        #expect(try await queue.load(first.key)?.encode() == legacy.encode())
        _ = try await queue.save(upload("v008.txt"))
        #expect(try Data(contentsOf: path) == original)
        try await queue.clear(first.key, requestID: legacy.request.id)
        #expect(try await queue.list().map(\.name) == ["v008.txt"])
    }

    @Test func corruptEntryIsIsolatedAndDiscardCannotRemoveAChangedRecord() async throws {
        let fixture = QueueFixture(); defer { fixture.remove() }
        let queue = FileUploadQueue(directory: fixture.root, cipher: cipher())
        let first = try await queue.save(upload("damaged.txt")); let second = try await queue.save(upload("healthy.txt"))
        let path = fixture.root.appendingPathComponent(first.key).appendingPathComponent("pending.enc")
        let valid = try Data(contentsOf: path)
        var damaged = valid; damaged[damaged.count - 1] ^= 1; try damaged.write(to: path)
        let entries = try await queue.list()
        #expect(entries.first?.blocked == true); #expect(entries.last?.blocked == false)
        #expect(try await queue.load(second.key)?.request.name == "healthy.txt")
        await #expect(throws: (any Error).self) { try await queue.save(upload("new.txt")) }
        try valid.write(to: path)
        await #expect(throws: (any Error).self) { try await queue.clear(first.key, requestID: nil) }
        try damaged.write(to: path); try await queue.clear(first.key, requestID: nil)
        #expect(try await queue.list() == [second])
    }

    @Test func retryIsIdempotentAndRemovingAnItemPreservesFifoOrder() async throws {
        let fixture = QueueFixture(); defer { fixture.remove() }
        let queue = FileUploadQueue(directory: fixture.root, cipher: cipher())
        let first = try upload("first.txt"); let a = try await queue.save(first)
        let b = try await queue.save(upload("second.txt"))
        #expect(try await queue.save(first) == a); #expect(try await queue.list().count == 2)
        try await queue.clear(a.key, requestID: a.requestID); try await queue.clear(a.key, requestID: a.requestID)
        let c = try await queue.save(upload("third.txt"))
        #expect(try await queue.list() == [b, c])
        await #expect(throws: (any Error).self) { try await queue.load("../outside") }
        await #expect(throws: (any Error).self) { try await queue.clear("../outside", requestID: nil) }
    }

    @Test func independentWritersCannotExceedTheQueueCapacity() async throws {
        let fixture = QueueFixture(); defer { fixture.remove() }
        let saved = await withTaskGroup(of: Bool.self) { group in
            for number in 1...9 {
                group.addTask {
                    do { _ = try await FileUploadQueue(directory: fixture.root, cipher: cipher()).save(upload("\(number).txt")); return true }
                    catch { return false }
                }
            }
            var count = 0
            for await result in group { if result { count += 1 } }
            return count
        }
        #expect(saved == 5)
        #expect(try await FileUploadQueue(directory: fixture.root, cipher: cipher()).list().count == 5)
    }

    @Test func anInconsistentRecoveredWorkspaceIsRejectedWithoutRemovingRecords() async throws {
        let fixture = QueueFixture(); defer { fixture.remove() }
        let queue = FileUploadQueue(directory: fixture.root, cipher: cipher())
        let first = try await queue.save(upload("original.txt"))
        let foreign = try upload("foreign.txt", workspace: "http://127.0.0.1:7170")
        let key = "queue-00000000000000000002-" + foreign.request.id
        try await FileUploadJournal(directory: fixture.root.appendingPathComponent(key), cipher: cipher()).save(foreign)
        await #expect(throws: (any Error).self) { try await queue.list() }
        #expect(FileManager.default.fileExists(atPath: fixture.root.appendingPathComponent(first.key).appendingPathComponent("pending.enc").path))
        #expect(FileManager.default.fileExists(atPath: fixture.root.appendingPathComponent(key).appendingPathComponent("pending.enc").path))
    }

    @Test func duplicateIdsAndExcessBytesFailRecoveryWithoutDeletingRecords() async throws {
        for duplicate in [true, false] {
            let fixture = QueueFixture(); defer { fixture.remove() }
            let original = try upload("retained.bin", size: duplicate ? 8 : InputRules.maxBytes)
            var paths: [URL] = []
            for index in 1...3 {
                let value = try duplicate ? original : upload("retained-\(index).bin", size: InputRules.maxBytes)
                let key = "queue-" + String(format: "%020d", index) + "-" + value.request.id
                let path = fixture.root.appendingPathComponent(key)
                try await FileUploadJournal(directory: path, cipher: cipher()).save(value)
                paths.append(path.appendingPathComponent("pending.enc"))
            }
            await #expect(throws: (any Error).self) { try await FileUploadQueue(directory: fixture.root, cipher: cipher()).list() }
            #expect(paths.allSatisfy { FileManager.default.fileExists(atPath: $0.path) })
        }
    }
}
