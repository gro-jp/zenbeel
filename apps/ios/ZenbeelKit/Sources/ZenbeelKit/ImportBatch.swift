// SPDX-License-Identifier: MIT OR Apache-2.0
import Foundation

public struct ImportFile: Sendable {
    public let name: String
    public let bytes: Data
    public init(name: String, bytes: Data) { self.name = name; self.bytes = bytes }
    public static func read(_ url: URL) throws -> ImportFile {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var bytes = Data()
        while let chunk = try handle.read(upToCount: 64 * 1024), !chunk.isEmpty {
            try InputRules.size(bytes.count + chunk.count)
            bytes.append(chunk)
        }
        return ImportFile(name: url.lastPathComponent, bytes: bytes)
    }
}

/// A temporary selection, read one source at a time. Only Save hands bytes to
/// the encrypted transfer queue. Cancelling never removes accepted transfers.
@MainActor public final class ImportBatch<Source: Hashable> {
    private var sources: [Source]
    private let client: LibraryClient
    private let transfers: TransferSession
    private let folder: String?
    private let folders: [LibraryItem]
    private let load: @MainActor (Source) async throws -> ImportFile
    private var index = 0
    public let total: Int
    public private(set) var operating = false
    public private(set) var draft: UploadDraft?
    public private(set) var error: String?
    public private(set) var reviewName = ""
    public private(set) var reviewFolder: String?
    public var remaining: Int { total - index }
    public var position: Int { min(index + 1, total) }
    public var hasRemaining: Bool { remaining > 0 }

    public init(sources: [Source], client: LibraryClient, transfers: TransferSession,
                folder: String? = nil, folders: [LibraryItem] = [],
                load: @escaping @MainActor (Source) async throws -> ImportFile) throws {
        guard !sources.isEmpty, sources.count <= FileUploadQueue.maxFiles, Set(sources).count == sources.count else {
            throw ClientError.invalid("Choose between 1 and 5 different files.")
        }
        self.sources = sources; total = sources.count; self.client = client
        self.transfers = transfers; self.folder = folder; self.folders = folders; self.load = load
    }

    @discardableResult public func review() async -> Bool {
        guard !operating else { return false }
        operating = true; defer { operating = false }
        return await reviewCurrent()
    }
    private func reviewCurrent() async -> Bool {
        guard hasRemaining else { return false }
        if draft != nil { return true }
        error = nil
        guard transfers.canAdd else {
            error = "Resolve pending transfers or free queue capacity, then continue reviewing. Your remaining selection is kept while the app stays open."
            return false
        }
        do {
            let file = try await load(sources[index])
            draft = try UploadDraft(name: file.name, bytes: file.bytes, folder: folder, folders: folders)
            reviewName = file.name; reviewFolder = draft?.folder
            await client.activity("upload_review", screen: true)
            return true
        } catch {
            self.error = "This file could not be read: \(error.localizedDescription) Retry reading, Skip, or Cancel remaining."
            await client.activity("import_read_failed")
            return false
        }
    }

    @discardableResult public func save(name: String, folder: String?) async -> Bool {
        guard !operating, let draft, hasRemaining else { return false }
        operating = true; defer { operating = false }; error = nil
        do {
            let request = try draft.request(name: name, folder: folder)
            let destination = try draft.destination(folder)
            if let rejection = transfers.validation(size: request.size, workspace: client.workspace) {
                error = rejection; return false
            }
            await client.activity("upload_review_save")
            _ = await transfers.submit(client: client, request: request, destination: destination)
            // A lost response or local persistence error still transfers ownership
            // to TransferSession, which preserves the exact request for Retry.
            guard transfers.items.contains(where: { $0.entry.requestID == request.id }) else {
                error = transfers.rejection ?? "The transfer could not accept this file. Review it again."
                return false
            }
            advance()
            _ = await reviewCurrent()
            return true
        } catch { self.error = error.localizedDescription; return false }
    }

    @discardableResult public func skip() async -> Bool {
        guard !operating, hasRemaining else { return false }
        operating = true; defer { operating = false }
        await client.activity("import_skip")
        advance(); _ = await reviewCurrent(); return true
    }
    @discardableResult public func cancel() -> Bool {
        guard !operating else { return false }
        index = total; sources.removeAll(); draft = nil; error = nil; reviewName = ""; reviewFolder = nil; return true
    }
    @discardableResult public func edit(_ reviewed: UploadDraft, name: String, folder: String?) throws -> Bool {
        guard !operating, draft?.id == reviewed.id else { return false }
        _ = try reviewed.destination(folder)
        reviewName = name; reviewFolder = folder; error = nil
        return true
    }
    public func clearError() { if !operating { error = nil } }
    private func advance() { index += 1; draft = nil; error = nil; reviewName = ""; reviewFolder = nil; if !hasRemaining { sources.removeAll() } }
}
