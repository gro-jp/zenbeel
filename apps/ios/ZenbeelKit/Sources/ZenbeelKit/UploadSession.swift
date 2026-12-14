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
        self.name = try InputRules.name(name)
        try InputRules.size(bytes.count)
        if let folder {
            guard let id = UUID(uuidString: folder) else { throw ClientError.invalid("Invalid folder.") }
            self.folder = id.uuidString.lowercased()
        } else { self.folder = nil }
        size = bytes.count; content = bytes; id = UUID().uuidString.lowercased()
    }
    var boundary: String { "Zenbeel-\(id)" }
    func body() throws -> Data { try Multipart.file(name: name, bytes: content, folder: folder, boundary: boundary) }
    func matches(_ item: LibraryItem) -> Bool {
        item.kind == "file" && item.name == name && item.parentID?.lowercased() == folder &&
        item.byteSize == Int64(size) && item.trashedAt == nil && UUID(uuidString: item.id) != nil
    }
}

public enum UploadPhase: Sendable { case idle, uploading, failed, saved }
public struct UploadState: Sendable {
    public let phase: UploadPhase
    public let name: String
    public let destination: String
    public let message: String?
    public let receipt: LibraryItem?
    public var hasPending: Bool { phase == .uploading || phase == .failed }
    init(phase: UploadPhase = .idle, name: String = "", destination: String = "All files", message: String? = nil, receipt: LibraryItem? = nil) {
        self.phase = phase; self.name = name; self.destination = destination; self.message = message; self.receipt = receipt
    }
}

/// One in-memory upload bound to its original workspace, independent of library refreshes.
@MainActor public final class UploadSession: ObservableObject {
    private struct Pending { let client: LibraryClient; let request: UploadRequest }
    private var pending: Pending?
    @Published public private(set) var state = UploadState()
    public var hasPending: Bool { state.hasPending }
    public init() { }

    public func submit(client: LibraryClient, request: UploadRequest, destination: String = "All files") async -> Bool {
        guard pending == nil else { return false }
        pending = Pending(client: client, request: request)
        state = UploadState(phase: .uploading, name: request.name, destination: destination)
        return await attempt("upload_start")
    }
    public func retry() async -> Bool {
        guard pending != nil, state.phase == .failed else { return false }
        update(.uploading)
        return await attempt("upload_retry")
    }
    private func update(_ phase: UploadPhase, message: String? = nil, receipt: LibraryItem? = nil) {
        state = UploadState(phase: phase, name: state.name, destination: state.destination, message: message, receipt: receipt)
    }
    private func attempt(_ action: String) async -> Bool {
        guard let upload = pending else { return false }
        do {
            await upload.client.activity(action)
            let receipt = try await upload.client.upload(request: upload.request)
            pending = nil
            update(.saved, receipt: receipt)
            await upload.client.activity("upload_saved")
            return true
        } catch {
            if state.phase == .saved { return true }
            update(.failed, message: error is CancellationError ? "Upload interrupted. Choose Retry while this app remains open." : error.localizedDescription)
            await upload.client.activity("upload_failed")
            return false
        }
    }
    public func discard() async -> Bool {
        guard state.phase == .failed, let upload = pending else { return false }
        pending = nil; state = UploadState()
        await upload.client.activity("upload_discard")
        return true
    }
    public func dismiss() -> Bool {
        guard state.phase == .saved else { return false }
        state = UploadState(); return true
    }
}
