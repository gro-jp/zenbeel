// SPDX-License-Identifier: MIT OR Apache-2.0
import Darwin
import Foundation

/// A listing contains metadata only. File bytes are opened for one transfer at a time.
public struct QueueEntry: Sendable, Equatable {
    public let key: String
    public let requestID: String?
    public let name: String
    public let destination: String
    public let workspace: String?
    public let size: Int
    public let blocked: Bool
    init(key: String, upload: RetainedUpload?) {
        self.key = key; requestID = upload?.request.id
        name = upload?.request.name ?? "Upload recovery unavailable"
        destination = upload?.destination ?? "Unknown destination"
        workspace = upload?.workspace; size = upload?.request.size ?? 0; blocked = upload == nil
    }
}

public protocol UploadQueueStore: Sendable {
    func list() async throws -> [QueueEntry]
    func load(_ key: String) async throws -> RetainedUpload?
    @discardableResult func save(_ upload: RetainedUpload) async throws -> QueueEntry
    func clear(_ key: String, requestID: String?) async throws
}

/// Identifies a possibly published record when a durability barrier fails.
public struct QueueSaveFailure: Error, LocalizedError, Sendable {
    public let key: String
    public let message: String
    public var errorDescription: String? { message }
    public init(key: String, message: String) { self.key = key; self.message = message }
}

/// Five independent encrypted records, with no plaintext metadata index.
/// The v0.0.7 record remains in its original location and is always listed first.
public actor FileUploadQueue: UploadQueueStore {
    public static let maxFiles = 5
    public static let maxBytes = 50 * 1024 * 1024
    private let directory: URL
    private let cipher: any UploadCipher
    private let durability: any JournalDurability
    private var journals: [String: UploadJournalFiles] = [:]
    private static let legacy = "legacy"

    public init(directory: URL, cipher: any UploadCipher, durability: any JournalDurability = FileJournalDurability()) {
        self.directory = directory.standardizedFileURL; self.cipher = cipher; self.durability = durability
    }

    public func list() throws -> [QueueEntry] { try locked { try listLocked() } }
    public func load(_ key: String) throws -> RetainedUpload? {
        try locked {
            let upload = try journal(key).load()
            if let upload { try validate(key, upload: upload) }
            return upload
        }
    }

    @discardableResult public func save(_ upload: RetainedUpload) throws -> QueueEntry {
        try locked {
            let entries = try listLocked()
            guard !entries.contains(where: \.blocked) else { throw failure("Recover or discard the unreadable copy before adding files.") }
            guard entries.allSatisfy({ $0.workspace == upload.workspace }) else { throw failure("Queued files belong to another workspace.") }
            if let existing = entries.first(where: { $0.requestID == upload.request.id }) {
                do { try journal(existing.key).save(upload) }
                catch { throw QueueSaveFailure(key: existing.key, message: error.localizedDescription) }
                return existing
            }
            guard entries.count < Self.maxFiles, entries.reduce(0, { $0 + $1.size }) + upload.request.size <= Self.maxBytes else {
                throw failure("The queue holds up to 5 files and 50 MiB. Finish or discard a pending transfer before adding this file.")
            }
            let maximum = try keys().compactMap { Self.sequence($0) }.max() ?? 0
            guard maximum < UInt64.max else { throw failure("The queue sequence is exhausted.") }
            let key = "queue-" + String(format: "%020llu", maximum + 1) + "-" + upload.request.id
            do { try journal(key).save(upload) }
            catch { throw QueueSaveFailure(key: key, message: error.localizedDescription) }
            return QueueEntry(key: key, upload: upload)
        }
    }

    public func clear(_ key: String, requestID: String?) throws {
        try locked {
            try journal(key).clear(requestID: requestID)
            if key != Self.legacy { try removeEmpty(key) }
            try durability.syncDirectory(directory)
            try durability.syncDirectory(directory.deletingLastPathComponent())
        }
    }

    private func listLocked() throws -> [QueueEntry] {
        let candidates = [Self.legacy] + (try keys())
        var entries: [QueueEntry] = []
        for key in candidates {
            do {
                if let upload = try journal(key).load() {
                    try validate(key, upload: upload)
                    entries.append(QueueEntry(key: key, upload: upload))
                } else if key != Self.legacy { try removeEmpty(key) }
            } catch { entries.append(QueueEntry(key: key, upload: nil)) }
        }
        guard entries.count <= Self.maxFiles else { throw failure("The queue contains too many records. All copies were kept.") }
        guard Set(entries.compactMap(\.workspace)).count <= 1 else { throw failure("The queue contains inconsistent workspaces. All copies were kept.") }
        let identities = entries.compactMap(\.requestID)
        guard Set(identities).count == identities.count, entries.reduce(0, { $0 + $1.size }) <= Self.maxBytes else {
            throw failure("The queue contains duplicate requests or exceeds 50 MiB. All copies were kept.")
        }
        return entries
    }

    private func journal(_ key: String) throws -> UploadJournalFiles {
        guard key == Self.legacy || Self.sequence(key) != nil else { throw failure("Invalid queue record.") }
        if let existing = journals[key] { return existing }
        let value = UploadJournalFiles(directory: key == Self.legacy ? directory : directory.appendingPathComponent(key), cipher: cipher, durability: durability)
        journals[key] = value
        return value
    }
    private func validate(_ key: String, upload: RetainedUpload) throws {
        guard key == Self.legacy || key.hasSuffix("-" + upload.request.id) else { throw failure("The queue record changed. Its copy was kept.") }
    }
    private static func sequence(_ key: String) -> UInt64? {
        guard key.utf8.count == 63, key.hasPrefix("queue-") else { return nil }
        let digits = String(key.dropFirst(6).prefix(20))
        let suffix = String(key.dropFirst(27))
        guard key[key.index(key.startIndex, offsetBy: 26)] == "-", digits.allSatisfy({ $0 >= "0" && $0 <= "9" }),
              let uuid = UUID(uuidString: suffix), uuid.uuidString.lowercased() == suffix else { return nil }
        return UInt64(digits)
    }
    private func keys() throws -> [String] {
        var result: [String] = []
        guard let enumerator = FileManager.default.enumerator(at: directory, includingPropertiesForKeys: nil, options: [.skipsSubdirectoryDescendants]) else {
            throw failure("The upload queue could not be read.")
        }
        for case let url as URL in enumerator {
            let name = url.lastPathComponent
            if name.hasPrefix("queue-") {
                guard Self.sequence(name) != nil, result.count < Self.maxFiles else { throw failure("Unsupported queue records were kept.") }
                result.append(name)
            }
        }
        return result.sorted()
    }
    private func removeEmpty(_ key: String) throws {
        let child = directory.appendingPathComponent(key)
        let names = try FileManager.default.contentsOfDirectory(atPath: child.path)
        guard names.allSatisfy({ $0 == ".lock" }) else { throw failure("Unexpected queue data was kept.") }
        if names.contains(".lock") { try FileManager.default.removeItem(at: child.appendingPathComponent(".lock")) }
        try FileManager.default.removeItem(at: child)
        journals.removeValue(forKey: key)
        try durability.syncDirectory(directory)
    }
    private func locked<T>(_ operation: () throws -> T) throws -> T {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        var info = stat()
        guard lstat(directory.path, &info) == 0, info.st_mode & S_IFMT == S_IFDIR else { throw failure("Invalid queue directory.") }
        var values = URLResourceValues(); values.isExcludedFromBackup = true
        var root = directory; try root.setResourceValues(values)
        #if os(iOS)
        try FileManager.default.setAttributes([.protectionKey: FileProtectionType.complete], ofItemAtPath: directory.path)
        #endif
        let descriptor = Darwin.open(directory.appendingPathComponent(".queue.lock").path, O_RDWR | O_CREAT | O_NOFOLLOW | O_NONBLOCK, 0o600)
        guard descriptor >= 0 else { throw failure("The queue is unavailable. Its records were kept.") }
        defer { Darwin.close(descriptor) }
        guard fstat(descriptor, &info) == 0, info.st_mode & S_IFMT == S_IFREG, info.st_nlink == 1,
              flock(descriptor, LOCK_EX) == 0 else { throw failure("The queue could not be locked.") }
        defer { flock(descriptor, LOCK_UN) }
        return try operation()
    }
    private func failure(_ message: String) -> ClientError { .invalid(message) }
}
