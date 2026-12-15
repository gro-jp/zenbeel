// SPDX-License-Identifier: MIT OR Apache-2.0
import Combine
import Foundation

/// One logical upload. Data value semantics preserve bytes across explicit retries.
public struct UploadRequest: Sendable {
    public let id: String
    public let name: String
    public let folder: String?
    public let size: Int
    private let content: Data
    public init(name: String, bytes: Data, folder: String? = nil) throws {
        try self.init(name: name, bytes: bytes, folder: folder, id: UUID().uuidString.lowercased())
    }
    init(name: String, bytes: Data, folder: String?, id: String) throws {
        self.name = try InputRules.name(name)
        try InputRules.size(bytes.count)
        guard let identity = UUID(uuidString: id), id.utf8.count == 36,
              identity.uuidString.lowercased() == id.lowercased() else { throw ClientError.invalid("Invalid upload identity.") }
        if let folder {
            guard let id = UUID(uuidString: folder) else { throw ClientError.invalid("Invalid folder.") }
            self.folder = id.uuidString.lowercased()
        } else { self.folder = nil }
        size = bytes.count; content = bytes; self.id = identity.uuidString.lowercased()
    }
    var persistenceBytes: Data { content }
    var boundary: String { "Zenbeel-\(id)" }
    func body() throws -> Data { try Multipart.file(name: name, bytes: content, folder: folder, boundary: boundary) }
    func matches(_ item: LibraryItem) -> Bool {
        item.kind == "file" && item.name == name && item.parentID?.lowercased() == folder &&
        item.byteSize == Int64(size) && item.trashedAt == nil && UUID(uuidString: item.id) != nil
    }
}

public enum UploadPhase: Sendable { case idle, queued, uploading, failed, saved, blocked }
public struct UploadState: Sendable {
    public let phase: UploadPhase
    public let name: String
    public let destination: String
    public let message: String?
    public let receipt: LibraryItem?
    public let workspace: String?
    public let durable: Bool
    public let cleanupPending: Bool
    public var hasPending: Bool { phase == .queued || phase == .uploading || phase == .failed || phase == .blocked || cleanupPending }
    init(phase: UploadPhase = .idle, name: String = "", destination: String = "All files", message: String? = nil,
         receipt: LibraryItem? = nil, workspace: String? = nil, durable: Bool = false, cleanupPending: Bool = false) {
        self.phase = phase; self.name = name; self.destination = destination; self.message = message; self.receipt = receipt
        self.workspace = workspace; self.durable = durable; self.cleanupPending = cleanupPending
    }
}

/// One durable request. Recovery never starts a file transmission automatically.
@MainActor public final class UploadSession: ObservableObject {
    private struct Pending { let client: LibraryClient; let record: RetainedUpload; var persisted: Bool }
    private var pending: Pending?
    private let journal: any UploadJournal
    private let clientFactory: @MainActor (String) throws -> LibraryClient
    private var loaded = false
    private var operating = false
    @Published public private(set) var state = UploadState()
    public var hasPending: Bool { !loaded || state.hasPending }
    public init(journal: any UploadJournal, clientFactory: @escaping @MainActor (String) throws -> LibraryClient = { try LibraryClient(address: $0) }) {
        self.journal = journal; self.clientFactory = clientFactory
    }

    public func recover() async -> Bool {
        guard !operating else { return false }
        operating = true; defer { operating = false }
        return await recoverLocked()
    }
    private func recoverLocked() async -> Bool {
        if loaded && state.phase != .blocked { return true }
        do {
            if let record = try await journal.load() {
                pending = Pending(client: try clientFactory(record.workspace), record: record, persisted: true)
                state = UploadState(phase: .failed, name: record.request.name, destination: record.destination,
                    message: "Recovered an upload awaiting confirmation. Choose Retry to check its result.", workspace: record.workspace, durable: true)
            } else { pending = nil; state = UploadState() }
            loaded = true
            return true
        } catch {
            loaded = true
            state = UploadState(phase: .blocked,
                message: "Cannot reopen the retained upload. Unlock your device or free storage, then retry recovery. The local copy was kept.")
            return false
        }
    }

    public func submit(client: LibraryClient, request: UploadRequest, destination: String = "All files") async -> Bool {
        guard !operating else { return false }
        operating = true; defer { operating = false }
        if !loaded { _ = await recoverLocked() }
        guard pending == nil, !state.hasPending else { return false }
        do {
            let record = try RetainedUpload(workspace: client.workspace, destination: destination, request: request)
            pending = Pending(client: client, record: record, persisted: false)
            state = UploadState(phase: .uploading, name: request.name, destination: record.destination, workspace: record.workspace)
        } catch { return false }
        return await attempt("upload_start")
    }
    public func retry(action: String = "upload_retry") async -> Bool {
        guard !operating, pending != nil, state.phase == .failed else { return false }
        operating = true; defer { operating = false }
        update(.uploading)
        return await attempt(action)
    }
    private func update(_ phase: UploadPhase, message: String? = nil, receipt: LibraryItem? = nil, durable: Bool? = nil, cleanupPending: Bool? = nil) {
        state = UploadState(phase: phase, name: state.name, destination: state.destination, message: message,
            receipt: receipt ?? state.receipt, workspace: state.workspace, durable: durable ?? state.durable, cleanupPending: cleanupPending ?? state.cleanupPending)
    }
    private func attempt(_ action: String) async -> Bool {
        guard let upload = pending else { return false }
        do {
            if !upload.persisted {
                do {
                    try await journal.save(upload.record)
                    pending?.persisted = true
                    update(.uploading, durable: true)
                } catch {
                    update(.failed, message: "The local copy could not be saved. No upload was sent. Free storage or unlock your device, then choose Retry.")
                    await upload.client.activity("upload_persist_failed")
                    return false
                }
                await upload.client.activity("upload_persisted")
            }
            await upload.client.activity(action)
            let receipt = try await upload.client.upload(request: upload.record.request)
            update(.saved, receipt: receipt, cleanupPending: true)
            _ = await clearSavedLocked()
            await upload.client.activity("upload_saved")
            return true
        } catch {
            if state.phase == .saved { return true }
            update(.failed, message: error is CancellationError ? "Upload interrupted. The local copy is saved; choose Retry when ready." : error.localizedDescription)
            await upload.client.activity("upload_failed")
            return false
        }
    }
    private func clearSavedLocked() async -> Bool {
        guard let upload = pending else { return false }
        do {
            try await journal.clear(requestID: upload.record.request.id)
            pending = nil
            update(.saved, durable: false, cleanupPending: false)
            return true
        } catch {
            update(.saved, message: "Saved on the server. The retained local copy could not be removed; choose Remove local copy.")
            return false
        }
    }
    public func cleanup() async -> Bool {
        guard !operating, state.phase == .saved, state.cleanupPending else { return false }
        operating = true; defer { operating = false }
        let client = pending?.client
        let removed = await clearSavedLocked()
        await client?.activity("upload_cleanup")
        return removed
    }
    public func discard() async -> Bool {
        guard !operating, state.phase == .failed || state.phase == .blocked else { return false }
        operating = true; defer { operating = false }
        let client = pending?.client
        do { try await journal.clear(requestID: pending?.record.request.id) }
        catch {
            update(state.phase, message: "The local copy could not be removed. It was kept; try again after unlocking your device or freeing storage.")
            await client?.activity("upload_discard")
            return false
        }
        pending = nil; state = UploadState(); loaded = true
        await client?.activity("upload_discard")
        return true
    }
    public func dismiss() -> Bool {
        guard !operating, state.phase == .saved, !state.cleanupPending else { return false }
        state = UploadState(); return true
    }
}
