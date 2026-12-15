// SPDX-License-Identifier: MIT OR Apache-2.0
import Combine
import Foundation

public struct TransferItem: Sendable, Identifiable {
    public let entry: QueueEntry
    public let state: UploadState
    public var id: String { entry.key }
}

private struct SelectedUploadJournal: UploadJournal {
    let store: any UploadQueueStore
    let entry: QueueEntry
    func load() async throws -> RetainedUpload? {
        let record = try await store.load(entry.key)
        guard let record, record.request.id == entry.requestID, record.workspace == entry.workspace else {
            throw ClientError.invalid("The retained upload changed. Recover the queue before retrying.")
        }
        return record
    }
    func save(_ upload: RetainedUpload) async throws { _ = try await store.save(upload) }
    func clear(requestID: String?) async throws { try await store.clear(entry.key, requestID: requestID) }
}

/// Metadata stays in memory; only the currently attempted request contains file bytes.
/// Save starts immediately when the queue is empty. Existing work needs explicit Resume.
@MainActor public final class TransferSession: ObservableObject {
    private struct Unsaved { let record: RetainedUpload; let client: LibraryClient; var key: String }
    private let store: any UploadQueueStore
    private let clientFactory: @MainActor (String) throws -> LibraryClient
    private var clients: [String: LibraryClient] = [:]
    private var unsaved: Unsaved?
    private var loaded = false
    private var recoveryBlocked = false
    private var selected: String?
    @Published public private(set) var operating = false
    @Published public private(set) var items: [TransferItem] = []
    @Published public private(set) var state = UploadState()
    @Published public private(set) var rejection: String?
    public var hasPending: Bool { !loaded || recoveryBlocked || items.contains { $0.state.hasPending } }
    public var pendingCount: Int { items.filter { $0.state.hasPending }.count }
    public var pendingBytes: Int { items.filter { $0.state.hasPending }.reduce(0) { $0 + $1.entry.size } }
    public var canAdd: Bool { !operating && loaded && !recoveryBlocked && unsaved == nil &&
        !items.contains { $0.state.phase == .blocked || $0.state.cleanupPending } &&
        pendingCount < FileUploadQueue.maxFiles && pendingBytes < FileUploadQueue.maxBytes }

    public init(store: any UploadQueueStore, clientFactory: @escaping @MainActor (String) throws -> LibraryClient = { try LibraryClient(address: $0) }) {
        self.store = store; self.clientFactory = clientFactory
    }
    public func validation(size: Int, workspace: String) -> String? {
        if !loaded || recoveryBlocked || unsaved != nil || items.contains(where: { $0.state.phase == .blocked || $0.state.cleanupPending }) {
            return "Recover or clean up the retained copy before adding files."
        }
        let pending = items.filter { $0.state.hasPending }
        if pending.contains(where: { $0.entry.workspace != workspace }) { return "Queued files belong to another workspace." }
        if pending.count >= FileUploadQueue.maxFiles || pendingBytes + size > FileUploadQueue.maxBytes {
            return "The queue holds up to 5 files and 50 MiB. Finish or discard a pending transfer before adding this file."
        }
        return nil
    }

    public func recover() async -> Bool {
        guard !operating, unsaved == nil else { return false }
        operating = true; defer { operating = false }
        return await recoverLocked()
    }
    private func recoverLocked() async -> Bool {
        do {
            let entries = try await store.list()
            let previous = Dictionary(uniqueKeysWithValues: items.map { ($0.id, $0) })
            let completed = items.filter { !$0.state.hasPending }
            items = entries.map { entry in
                if let old = previous[entry.key], old.state.phase == .saved, old.entry.requestID == entry.requestID { return old }
                return TransferItem(entry: entry, state: makeState(entry, phase: entry.blocked ? .blocked : .failed,
                    message: entry.blocked ? "Cannot reopen this copy. Unlock the device or correct storage access, then retry recovery."
                    : "Recovered an upload awaiting confirmation. Choose Retry or Resume transfers.", durable: !entry.blocked))
            } + completed.suffix(5).filter { old in !entries.contains { $0.key == old.id } }
            loaded = true; recoveryBlocked = false
            select(items.first?.id)
            return !entries.contains(where: \.blocked)
        } catch {
            loaded = true; recoveryBlocked = true; selected = nil
            state = UploadState(phase: .blocked, message: "The queue could not be inspected. All copies were kept. Correct storage access and retry recovery.")
            return false
        }
    }

    public func submit(client: LibraryClient, request: UploadRequest, destination: String = "All files") async -> Bool {
        guard !operating else { return false }
        operating = true; defer { operating = false }
        if !loaded { _ = await recoverLocked() }
        rejection = validation(size: request.size, workspace: client.workspace)
        guard rejection == nil else { return false }
        let hadPending = hasPending
        do {
            let record = try RetainedUpload(workspace: client.workspace, destination: destination, request: request)
            clients[record.workspace] = client
            let key = "memory-" + request.id
            unsaved = Unsaved(record: record, client: client, key: key)
            put(QueueEntry(key: key, upload: record), state: makeState(QueueEntry(key: key, upload: record), phase: .uploading))
            guard let entry = await persistLocked() else { return false }
            if hadPending {
                await client.activity("transfer_queued")
                return true
            }
            return await attemptLocked(entry.key, action: "upload_start")
        } catch { rejection = error.localizedDescription; return false }
    }
    private func persistLocked() async -> QueueEntry? {
        guard let pending = unsaved else { return nil }
        do {
            let entry = try await store.save(pending.record)
            items.removeAll { $0.id == pending.key }
            unsaved = nil
            put(entry, state: makeState(entry, phase: .queued, message: "Saved on this device. Choose Resume transfers when ready.", durable: true))
            await pending.client.activity("upload_persisted")
            return entry
        } catch {
            let key = (error as? QueueSaveFailure)?.key ?? pending.key
            items.removeAll { $0.id == pending.key }
            unsaved?.key = key
            let entry = QueueEntry(key: key, upload: pending.record)
            put(entry, state: makeState(entry, phase: .failed,
                message: "The local copy could not be saved. No upload was sent. Keep the app open, correct storage access and choose Retry."))
            await pending.client.activity("upload_persist_failed")
            return nil
        }
    }

    public func retry(_ key: String? = nil) async -> Bool {
        guard !operating, let key = key ?? selected, let row = item(key), row.state.phase == .queued || row.state.phase == .failed else { return false }
        operating = true; defer { operating = false }
        return await retryLocked(key)
    }
    private func retryLocked(_ key: String) async -> Bool {
        var target = key
        if unsaved?.key == key {
            guard let persisted = await persistLocked() else { return false }
            target = persisted.key
        }
        return await attemptLocked(target, action: "upload_retry")
    }
    public func resume() async -> Bool {
        guard !operating, !recoveryBlocked, loaded else { return false }
        operating = true; defer { operating = false }
        let pending = items.filter { $0.state.hasPending }
        guard !pending.isEmpty else { return false }
        if let client = try? client(for: pending[0].entry) { await client.activity("transfer_resume") }
        for row in pending {
            guard row.state.phase == .queued || row.state.phase == .failed else { select(row.id); return false }
            guard await retryLocked(row.id), !items.contains(where: { $0.state.cleanupPending }) else { return false }
        }
        return true
    }
    private func attemptLocked(_ key: String, action: String) async -> Bool {
        guard let row = item(key), row.state.phase == .queued || row.state.phase == .failed else { return false }
        do {
            let api = try client(for: row.entry)
            let driver = UploadSession(journal: SelectedUploadJournal(store: store, entry: row.entry)) { _ in api }
            guard await driver.recover() else {
                put(row.entry, state: makeState(row.entry, phase: .blocked, message: "This copy could not be reopened. Retry recovery before sending it."))
                await api.activity("upload_recovery_failed")
                return false
            }
            put(row.entry, state: makeState(row.entry, phase: .uploading, durable: true))
            let saved = await driver.retry(action: action)
            put(row.entry, state: driver.state)
            return saved
        } catch {
            put(row.entry, state: makeState(row.entry, phase: .blocked, message: error.localizedDescription))
            return false
        }
    }

    public func cleanup(_ key: String? = nil) async -> Bool {
        guard !operating, let key = key ?? selected, let row = item(key), row.state.phase == .saved, row.state.cleanupPending else { return false }
        operating = true; defer { operating = false }
        var removed = false
        do {
            try await store.clear(key, requestID: row.entry.requestID)
            put(row.entry, state: UploadState(phase: .saved, name: row.state.name, destination: row.state.destination,
                receipt: row.state.receipt, workspace: row.state.workspace))
            removed = true
        } catch { put(row.entry, state: row.state) }
        if let api = try? client(for: row.entry) { await api.activity("upload_cleanup") }
        return removed
    }
    public func discard(_ key: String? = nil) async -> Bool {
        guard !operating, let key = key ?? selected, let row = item(key),
              row.state.phase == .failed || row.state.phase == .queued || row.state.phase == .blocked else { return false }
        operating = true; defer { operating = false }
        var removed = false
        do {
            if !key.hasPrefix("memory-") { try await store.clear(key, requestID: row.state.phase == .blocked ? nil : row.entry.requestID) }
            if unsaved?.key == key { unsaved = nil }
            items.removeAll { $0.id == key }; select(items.first(where: { $0.state.hasPending })?.id ?? items.last?.id)
            removed = true
        } catch {
            put(row.entry, state: makeState(row.entry, phase: row.state.phase,
                message: "The local copy could not be removed. It was kept; correct storage access and try again.", durable: row.state.durable))
        }
        if let api = try? client(for: row.entry) { await api.activity("upload_discard") }
        return removed
    }
    public func dismiss(_ key: String? = nil) -> Bool {
        guard !operating, let key = key ?? selected, let row = item(key), row.state.phase == .saved, !row.state.cleanupPending else { return false }
        items.removeAll { $0.id == key }; select(items.first(where: { $0.state.hasPending })?.id ?? items.last?.id)
        return true
    }
    public func select(_ key: String?) { selected = key; state = key.flatMap(item)?.state ?? UploadState() }
    private func item(_ key: String) -> TransferItem? { items.first { $0.id == key } }
    private func put(_ entry: QueueEntry, state: UploadState) {
        let row = TransferItem(entry: entry, state: state)
        if let index = items.firstIndex(where: { $0.id == entry.key }) { items[index] = row }
        else {
            let old = items.filter { !$0.state.hasPending }.dropLast(4).map(\.id)
            items.removeAll { old.contains($0.id) }
            items.append(row)
        }
        select(entry.key)
    }
    private func client(for entry: QueueEntry) throws -> LibraryClient {
        guard let workspace = entry.workspace else { throw ClientError.invalid("The retained workspace is unavailable.") }
        if let existing = clients[workspace] { return existing }
        let value = try clientFactory(workspace); clients[workspace] = value; return value
    }
    private func makeState(_ entry: QueueEntry, phase: UploadPhase, message: String? = nil, durable: Bool = false) -> UploadState {
        UploadState(phase: phase, name: entry.name, destination: entry.destination, message: message, workspace: entry.workspace, durable: durable)
    }
}
