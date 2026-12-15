// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation
import Testing
@testable import ZenbeelKit

private struct TestMaster: UploadKeyProvider {
    let key: Data
    init(_ byte: UInt8 = 42) { key = Data(repeating: byte, count: 32) }
    func masterKey(createIfMissing: Bool) throws -> Data { key }
}
private final class FailingDurability: JournalDurability, @unchecked Sendable {
    private let lock = NSLock()
    private var fileFailure = false
    private var directoryFailure = false
    func configure(file: Bool = false, directory: Bool = false) { lock.withLock { fileFailure = file; directoryFailure = directory } }
    func syncFile(_ url: URL) throws {
        if lock.withLock({ fileFailure }) { throw ClientError.invalid("File sync failed") }
        try FileJournalDurability().syncFile(url)
    }
    func syncDirectory(_ url: URL) throws {
        if lock.withLock({ directoryFailure }) { throw ClientError.invalid("Directory sync failed") }
        try FileJournalDurability().syncDirectory(url)
    }
}
private struct JournalFixture {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent("zenbeel-journal-\(UUID().uuidString)").appendingPathComponent("pending-upload-v1")
    func remove() { try? FileManager.default.removeItem(at: root.deletingLastPathComponent()) }
}

@Suite("Encrypted upload journal") struct FileUploadJournalTests {
    private func cipher(_ byte: UInt8 = 42) -> EnvelopeUploadCipher { EnvelopeUploadCipher(keyProvider: TestMaster(byte)) }
    private func upload(bytes: Data = Data("private document contents 家族".utf8)) throws -> RetainedUpload {
        try RetainedUpload(workspace: "http://127.0.0.1:7140", destination: "Private folder", request: UploadRequest(name: "secret-家族.txt", bytes: bytes))
    }

    @Test func actualEnvelopeEncryptionIsRandomizedAndAuthenticatesEveryPart() throws {
        let plain = try upload().encode()
        let first = try cipher().seal(plain); let second = try cipher().seal(plain)
        #expect(first != second)
        #expect(try cipher().open(first) == plain)
        #expect(first.range(of: Data("secret-".utf8)) == nil)
        for index in [0, first.count / 2, first.count - 1] {
            var damaged = first; damaged[index] ^= 1
            #expect(throws: (any Error).self) { try cipher().open(damaged) }
        }
        #expect(throws: (any Error).self) { try cipher(7).open(first) }
        #expect(throws: (any Error).self) { try cipher().open(Data(first.dropLast())) }
        #expect(throws: (any Error).self) { try cipher().open(Data()) }
    }

    @Test func diskRecordIsPrivateEncryptedAndReopensWithExactlyTheSameRequest() async throws {
        let fixture = JournalFixture(); defer { fixture.remove() }; let root = fixture.root
        let source = try upload(); let journal = FileUploadJournal(directory: root, cipher: cipher())
        #expect(try await journal.load() == nil)
        try await journal.save(source)
        let path = root.appendingPathComponent("pending.enc"); let encrypted = try Data(contentsOf: path)
        #expect(encrypted.range(of: Data("private document".utf8)) == nil)
        #expect(try FileManager.default.attributesOfItem(atPath: path.path)[.posixPermissions] as? Int == 0o600)
        #expect(try FileManager.default.attributesOfItem(atPath: root.path)[.posixPermissions] as? Int == 0o700)
        #expect(try await FileUploadJournal(directory: root, cipher: cipher()).load()?.encode() == source.encode())
        try await journal.save(source)
        #expect(try Data(contentsOf: path) == encrypted)
        await #expect(throws: (any Error).self) { try await journal.save(upload()) }
        #expect(try Data(contentsOf: path) == encrypted)
        await #expect(throws: (any Error).self) { try await journal.clear(requestID: "11111111-1111-4111-8111-111111111111") }
        try await journal.clear(requestID: source.request.id)
        try await journal.clear(requestID: source.request.id)
        #expect(try await FileUploadJournal(directory: root, cipher: cipher()).load() == nil)
    }

    @Test func corruptOrLockedRecordsAreKeptAndExplicitDiscardCannotRemoveAReplacement() async throws {
        let fixture = JournalFixture(); defer { fixture.remove() }; let root = fixture.root
        try await FileUploadJournal(directory: root, cipher: cipher()).save(upload())
        let path = root.appendingPathComponent("pending.enc"); let valid = try Data(contentsOf: path)
        let locked = FileUploadJournal(directory: root, cipher: cipher(7))
        await #expect(throws: (any Error).self) { try await locked.load() }
        #expect(try Data(contentsOf: path) == valid)
        var broken = valid; broken[broken.count - 1] ^= 1; try broken.write(to: path)
        let journal = FileUploadJournal(directory: root, cipher: cipher())
        await #expect(throws: (any Error).self) { try await journal.load() }
        await #expect(throws: (any Error).self) { try await journal.save(upload()) }
        #expect(try Data(contentsOf: path) == broken)
        try valid.write(to: path)
        await #expect(throws: (any Error).self) { try await journal.clear(requestID: nil) }
        #expect(try Data(contentsOf: path) == valid)
        try broken.write(to: path); try await journal.clear(requestID: nil)
        #expect(try await journal.load() == nil)
    }

    @Test func clearCannotRemoveChangedCiphertextEvenWithTheSameRequestID() async throws {
        let fixture = JournalFixture(); defer { fixture.remove() }
        let source = try upload()
        let journal = FileUploadJournal(directory: fixture.root, cipher: cipher())
        try await journal.save(source); _ = try await journal.load()
        let replacement = try RetainedUpload(workspace: source.workspace, destination: source.destination,
            request: UploadRequest(name: source.request.name, bytes: Data("different bytes".utf8), folder: source.request.folder, id: source.request.id))
        let path = fixture.root.appendingPathComponent("pending.enc")
        let encrypted = try cipher().seal(replacement.encode()); try encrypted.write(to: path)
        await #expect(throws: (any Error).self) { try await journal.clear(requestID: source.request.id) }
        #expect(try Data(contentsOf: path) == encrypted)
        _ = try await journal.load()
        try await journal.clear(requestID: source.request.id)
        #expect(try await journal.load() == nil)
    }

    @Test func failedDurabilityBarriersAreReportedAndPublishedBytesRemainRecoverable() async throws {
        let fixture = JournalFixture(); defer { fixture.remove() }; let root = fixture.root
        let source = try upload(); let sync = FailingDurability()
        let journal = FileUploadJournal(directory: root, cipher: cipher(), durability: sync)
        sync.configure(file: true)
        await #expect(throws: (any Error).self) { try await journal.save(source) }
        #expect(!FileManager.default.fileExists(atPath: root.appendingPathComponent("pending.enc").path))
        sync.configure(directory: true)
        await #expect(throws: (any Error).self) { try await journal.save(source) }
        #expect(FileManager.default.fileExists(atPath: root.appendingPathComponent("pending.enc").path))
        await #expect(throws: (any Error).self) { try await journal.load() }
        #expect(try await FileUploadJournal(directory: root, cipher: cipher()).load()?.encode() == source.encode())
        sync.configure(); try await journal.save(source)
        sync.configure(directory: true)
        await #expect(throws: (any Error).self) { try await journal.clear(requestID: source.request.id) }
        sync.configure(); try await journal.clear(requestID: source.request.id)
        #expect(try await journal.load() == nil)
        #expect(try FileManager.default.contentsOfDirectory(atPath: root.path).allSatisfy { !$0.hasSuffix(".tmp") })
    }

    @Test func concurrentWritersNeverReplaceEachOther() async throws {
        let fixture = JournalFixture(); defer { fixture.remove() }; let root = fixture.root
        let records = try [upload(), upload()]
        let successes = await withTaskGroup(of: String?.self) { group in
            for record in records {
                group.addTask {
                    do { try await FileUploadJournal(directory: root, cipher: cipher()).save(record); return record.request.id }
                    catch { return nil }
                }
            }
            var successes: [String] = []
            for await result in group { if let result { successes.append(result) } }
            return successes
        }
        #expect(successes.count == 1)
        #expect(try await FileUploadJournal(directory: root, cipher: cipher()).load()?.request.id == successes.first)
    }

    @Test func symlinksAndOversizedRecordsAreRejectedWithoutTouchingTheirTargets() async throws {
        let fixture = JournalFixture(); defer { fixture.remove() }; let root = fixture.root
        let journal = FileUploadJournal(directory: root, cipher: cipher()); _ = try await journal.load()
        let path = root.appendingPathComponent("pending.enc")
        let other = root.deletingLastPathComponent().appendingPathComponent("other")
        try Data("leave me".utf8).write(to: other)
        try FileManager.default.createSymbolicLink(at: path, withDestinationURL: other)
        await #expect(throws: (any Error).self) { try await journal.load() }
        await #expect(throws: (any Error).self) { try await journal.clear(requestID: nil) }
        await #expect(throws: (any Error).self) { try await journal.save(upload()) }
        #expect(try Data(contentsOf: other) == Data("leave me".utf8))
        try FileManager.default.removeItem(at: path)
        #expect(FileManager.default.createFile(atPath: path.path, contents: Data()))
        let handle = try FileHandle(forWritingTo: path)
        try handle.truncate(atOffset: UInt64(RetainedUpload.maxEncryptedBytes + 1)); try handle.close()
        await #expect(throws: (any Error).self) { try await journal.load() }
        #expect(FileManager.default.fileExists(atPath: path.path))
    }

    @Test func maximumSizedPayloadRemainsWithinTheEncryptedBound() async throws {
        let fixture = JournalFixture(); defer { fixture.remove() }; let root = fixture.root
        let source = try upload(bytes: Data(repeating: 219, count: InputRules.maxBytes))
        try await FileUploadJournal(directory: root, cipher: cipher()).save(source)
        let attributes = try FileManager.default.attributesOfItem(atPath: root.appendingPathComponent("pending.enc").path)
        #expect((attributes[.size] as! Int) <= RetainedUpload.maxEncryptedBytes)
        #expect(try await FileUploadJournal(directory: root, cipher: cipher()).load()?.request.persistenceBytes == source.request.persistenceBytes)
    }

    @Test func realFilesystemPermissionsPreventPublicationAndRemoval() async throws {
        let fixture = JournalFixture(); let root = fixture.root
        defer { try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: root.path); fixture.remove() }
        let journal = FileUploadJournal(directory: root, cipher: cipher()); let source = try upload()
        _ = try await journal.load()
        try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: root.path)
        await #expect(throws: (any Error).self) { try await journal.save(source) }
        #expect(try FileManager.default.attributesOfItem(atPath: root.path)[.posixPermissions] as? Int == 0o500)
        #expect(!FileManager.default.fileExists(atPath: root.appendingPathComponent("pending.enc").path))
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: root.path)
        try await journal.save(source)
        let retained = try Data(contentsOf: root.appendingPathComponent("pending.enc"))
        try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: root.path)
        await #expect(throws: (any Error).self) { try await journal.clear(requestID: source.request.id) }
        #expect(try Data(contentsOf: root.appendingPathComponent("pending.enc")) == retained)
    }
}
