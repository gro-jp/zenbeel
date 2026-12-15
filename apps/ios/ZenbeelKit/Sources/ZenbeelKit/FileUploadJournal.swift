// SPDX-License-Identifier: MIT OR Apache-2.0
import CryptoKit
import Darwin
import Foundation

public protocol JournalDurability: Sendable {
    func syncFile(_ url: URL) throws
    func syncDirectory(_ url: URL) throws
}

public struct FileJournalDurability: JournalDurability {
    public init() {}
    public func syncFile(_ url: URL) throws { try sync(url, directory: false) }
    public func syncDirectory(_ url: URL) throws { try sync(url, directory: true) }
    private func sync(_ url: URL, directory: Bool) throws {
        let descriptor = Darwin.open(url.path, O_RDONLY | O_NOFOLLOW | (directory ? O_DIRECTORY : 0))
        guard descriptor >= 0 else { throw journalFailure() }
        defer { Darwin.close(descriptor) }
        guard fsync(descriptor) == 0 else { throw journalFailure() }
    }
}

private func journalFailure() -> ClientError {
    .invalid("The retained local copy could not be read or saved safely. It was kept.")
}

/// A private, backup-excluded, single-record journal. Only encrypted bytes touch disk.
public actor FileUploadJournal: UploadJournal {
    private let files: UploadJournalFiles
    public init(directory: URL, cipher: any UploadCipher, durability: any JournalDurability = FileJournalDurability()) {
        files = UploadJournalFiles(directory: directory, cipher: cipher, durability: durability)
    }
    public func load() throws -> RetainedUpload? { try files.load() }
    public func save(_ upload: RetainedUpload) throws { try files.save(upload) }
    public func clear(requestID: String?) throws { try files.clear(requestID: requestID) }
}

/// Synchronous file operations let a queue hold one process lock across several journals.
/// Each owner serializes access; flock also protects independent instances/processes.
final class UploadJournalFiles {
    private let directory: URL
    private let cipher: any UploadCipher
    private let durability: any JournalDurability
    private var observedDigest: Data?
    private var record: URL { directory.appendingPathComponent("pending.enc") }

    public init(directory: URL, cipher: any UploadCipher, durability: any JournalDurability = FileJournalDurability()) {
        self.directory = directory.standardizedFileURL
        self.cipher = cipher
        self.durability = durability
    }

    public func load() throws -> RetainedUpload? {
        try locked {
            observedDigest = nil
            guard let encrypted = try readRecord() else { try syncDirectories(); return nil }
            observedDigest = digest(encrypted)
            let upload = try RetainedUpload.decode(cipher.open(encrypted))
            // Finish a publication whose directory sync was interrupted before a crash.
            try durability.syncFile(record)
            try syncDirectories()
            return upload
        }
    }

    public func save(_ upload: RetainedUpload) throws {
        try locked {
            let plaintext = try upload.encode()
            if let existing = try readRecord() {
                guard try RetainedUpload.decode(cipher.open(existing)).encode() == plaintext else { throw journalFailure() }
                try durability.syncFile(record)
                try syncDirectories()
                observedDigest = digest(existing)
                return
            }
            let encrypted = try cipher.seal(plaintext)
            guard encrypted.count <= RetainedUpload.maxEncryptedBytes else { throw journalFailure() }
            let temporary = directory.appendingPathComponent(".pending-\(UUID().uuidString).tmp")
            let descriptor = Darwin.open(temporary.path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
            guard descriptor >= 0 else { throw journalFailure() }
            let handle = FileHandle(fileDescriptor: descriptor, closeOnDealloc: true)
            defer { try? handle.close(); try? FileManager.default.removeItem(at: temporary) }
            #if os(iOS)
            try FileManager.default.setAttributes([.protectionKey: FileProtectionType.complete], ofItemAtPath: temporary.path)
            #endif
            try handle.write(contentsOf: encrypted)
            try durability.syncFile(temporary)
            try handle.close()
            guard Darwin.rename(temporary.path, record.path) == 0 else { throw journalFailure() }
            try syncDirectories()
            observedDigest = digest(encrypted)
        }
    }

    public func clear(requestID: String?) throws {
        try locked {
            if let existing = try readRecord() {
                if let observedDigest, observedDigest != digest(existing) { throw journalFailure() }
                if let requestID {
                    guard try RetainedUpload.decode(cipher.open(existing)).request.id == requestID else { throw journalFailure() }
                } else {
                    // A user may discard unreadable bytes, but only the exact record inspected.
                    guard observedDigest == digest(existing) else { throw journalFailure() }
                }
                guard Darwin.unlink(record.path) == 0 else { throw journalFailure() }
            }
            try syncDirectories()
            observedDigest = nil
        }
    }

    private func digest(_ bytes: Data) -> Data { Data(SHA256.hash(data: bytes)) }

    private func readRecord() throws -> Data? {
        let descriptor = Darwin.open(record.path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        if descriptor < 0 {
            if errno == ENOENT { return nil }
            throw journalFailure()
        }
        let handle = FileHandle(fileDescriptor: descriptor, closeOnDealloc: true)
        defer { try? handle.close() }
        var info = stat()
        guard fstat(descriptor, &info) == 0, info.st_mode & S_IFMT == S_IFREG, info.st_nlink == 1,
              info.st_size >= 0, info.st_size <= RetainedUpload.maxEncryptedBytes else { throw journalFailure() }
        var bytes = Data()
        while let chunk = try handle.read(upToCount: 65536), !chunk.isEmpty {
            guard bytes.count + chunk.count <= RetainedUpload.maxEncryptedBytes else { throw journalFailure() }
            bytes.append(chunk)
        }
        return bytes
    }

    private func syncDirectories() throws {
        try durability.syncDirectory(directory)
        // Make creation of the journal directory durable as well as its contents.
        try durability.syncDirectory(directory.deletingLastPathComponent())
    }

    private func locked<T>(_ operation: () throws -> T) throws -> T {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        var info = stat()
        guard lstat(directory.path, &info) == 0, info.st_mode & S_IFMT == S_IFDIR else { throw journalFailure() }
        var excluded = URLResourceValues(); excluded.isExcludedFromBackup = true
        var root = directory; try root.setResourceValues(excluded)
        #if os(iOS)
        try FileManager.default.setAttributes([.protectionKey: FileProtectionType.complete], ofItemAtPath: directory.path)
        #endif
        let lockFile = directory.appendingPathComponent(".lock")
        let descriptor = Darwin.open(lockFile.path, O_RDWR | O_CREAT | O_NOFOLLOW | O_NONBLOCK, 0o600)
        guard descriptor >= 0 else { throw journalFailure() }
        defer { Darwin.close(descriptor) }
        guard fstat(descriptor, &info) == 0, info.st_mode & S_IFMT == S_IFREG, info.st_nlink == 1,
              flock(descriptor, LOCK_EX) == 0 else { throw journalFailure() }
        defer { flock(descriptor, LOCK_UN) }
        // An interrupted write can leave only an encrypted temporary file. It is never a recovery record.
        for name in try FileManager.default.contentsOfDirectory(atPath: directory.path) {
            if name.hasPrefix(".pending-"), name.hasSuffix(".tmp"), UUID(uuidString: String(name.dropFirst(9).dropLast(4))) != nil {
                try FileManager.default.removeItem(at: directory.appendingPathComponent(name))
            }
        }
        return try operation()
    }
}
