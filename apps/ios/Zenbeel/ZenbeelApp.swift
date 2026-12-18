// SPDX-License-Identifier: MIT OR Apache-2.0
import SwiftUI
import ZenbeelKit

@main struct ZenbeelApp: App {
    @StateObject private var model = LibraryModel()
    @Environment(\.scenePhase) private var phase
    var body: some Scene {
        WindowGroup {
            LibraryView(model: model)
                .tint(Color(red: 0.11, green: 0.32, blue: 0.27))
                .onChange(of: phase) { _, phase in model.activity(phase == .active ? "foreground" : "background", screen: true) }
        }
    }
}

@MainActor final class LibraryModel: ObservableObject {
    @Published var library: Library?
    @Published var error: String?
    @Published var busy = false
    @Published var search = ""
    @Published var folder: String?
    @Published var section = "library"
    @Published var address: String
    @Published var share: SharePayload?
    @Published private(set) var preview: TextPreview?
    private var client: LibraryClient
    let uploads = TransferSession(store: UploadStorage.queue())
    @Published private(set) var draft: UploadDraft?
    private var draftClient: LibraryClient?
    @Published private(set) var importBatch: ImportBatch<URL>?
    @Published private(set) var importReviewVisible = false
    var hasUnconfirmedWork: Bool { uploads.hasPending || draft != nil || importBatch?.hasRemaining == true }
    var canAddUpload: Bool { !busy && draft == nil && importBatch == nil && uploads.canAdd }

    init() {
        let arguments = ProcessInfo.processInfo.arguments
        let index = arguments.firstIndex(of: "--workspace")
        let configured = index.flatMap { $0 + 1 < arguments.count ? arguments[$0 + 1] : nil }
            ?? UserDefaults.standard.string(forKey: "workspace") ?? "http://127.0.0.1:7140"
        address = configured
        client = (try? LibraryClient(address: configured)) ?? (try! LibraryClient(address: "http://127.0.0.1:7140"))
        recoverUpload()
    }
    func recoverUpload(retry: Bool = false) {
        guard !busy else { return }
        busy = true; error = nil
        Task {
            defer { busy = false }
            if retry { await client.activity("upload_recovery_retry") }
            let recovered = await uploads.recover()
            if let workspace = uploads.items.compactMap({ $0.entry.workspace }).first, let original = try? LibraryClient(address: workspace) {
                address = workspace; client = original
                UserDefaults.standard.set(workspace, forKey: "workspace")
                library = nil; folder = nil; search = ""
            }
            if !recovered { await client.activity("upload_recovery_failed") }
            else if uploads.state.durable { await client.activity("upload_recovered") }
            if !retry { await client.activity("library", screen: true) }
            do { library = try await client.library(folder: folder, search: search, trash: section == "trash") }
            catch { self.error = error.localizedDescription }
        }
    }
    func activity(_ name: String, screen: Bool = false) { Task { await client.activity(name, screen: screen) } }
    func navigate(_ section: String) {
        closePreview()
        self.section = section; folder = nil; search = ""
        activity(section, screen: true)
        if section == "library" || section == "trash" { refresh() }
    }
    func refresh() { perform { _ in } }
    func connect() {
        guard !busy, !hasUnconfirmedWork else { return }
        closePreview()
        do {
            client = try LibraryClient(address: address)
            UserDefaults.standard.set(address, forKey: "workspace")
            library = nil; folder = nil; search = ""
            activity("connect")
            refresh()
        } catch { self.error = error.localizedDescription }
    }
    func perform(_ operation: @escaping @Sendable (LibraryClient) async throws -> Void) {
        guard !busy else { return }
        busy = true; error = nil
        Task {
            defer { busy = false }
            do {
                try await operation(client)
                library = try await client.library(folder: folder, search: search, trash: section == "trash")
            } catch { self.error = error.localizedDescription }
        }
    }
    func createFolder(_ name: String) { perform { try await $0.createFolder(name) } }
    @discardableResult func upload(_ name: String, data: Data) -> Bool {
        guard canAddUpload else { return false }
        do {
            let request = try UploadRequest(name: name, bytes: data, folder: folder)
            if let message = uploads.validation(size: request.size, workspace: client.workspace) { error = message; return false }
            let destination = library?.parent?.name ?? "All files"
            performUpload { await self.uploads.submit(client: $0, request: request, destination: destination) }
            return true
        } catch { self.error = error.localizedDescription; return false }
    }
    private func performUpload(client api: LibraryClient? = nil, _ operation: @escaping @MainActor (LibraryClient) async -> Bool) {
        guard !busy else { return }
        let api = api ?? client
        busy = true; error = nil
        Task {
            defer { busy = false }
            if await operation(api), uploads.state.phase == .saved {
                do { library = try await api.library(folder: folder, search: search, trash: section == "trash") }
                catch { self.error = "Saved, but the library could not refresh. Use Refresh to update the list." }
            }
        }
    }
    func retryUpload() {
        if uploads.state.phase == .failed || uploads.state.phase == .queued { performUpload { _ in await self.uploads.retry() } }
    }
    func resumeTransfers() { performUpload { _ in await self.uploads.resume() } }
    func selectTransfer(_ key: String) {
        guard !busy else { return }
        uploads.select(key); activity("transfer_select")
    }
    func discardUpload() {
        let blocked = uploads.state.phase == .blocked
        if blocked || uploads.state.phase == .failed || uploads.state.phase == .queued {
            performUpload { api in
                let removed = await self.uploads.discard()
                if blocked { await api.activity("upload_discard") }
                return removed
            }
        }
    }
    func cleanupUpload() {
        if uploads.state.phase == .saved && uploads.state.cleanupPending { performUpload { _ in await self.uploads.cleanup() } }
    }
    func dismissUpload() {
        if uploads.dismiss() { activity("upload_dismiss") }
    }
    private func retainDraft(client api: LibraryClient, name: String, data: Data, folder: String?, folders: [ZenbeelKit.LibraryItem]) throws {
        let reviewed = try UploadDraft(name: name, bytes: data, folder: folder, folders: folders)
        draftClient = api; draft = reviewed
        Task { await api.activity("upload_review", screen: true) }
    }
    func reviewUpload(_ name: String, data: Data) {
        guard canAddUpload else { return }
        error = nil
        do { try retainDraft(client: client, name: name, data: data, folder: folder, folders: library?.folders ?? []) }
        catch { self.error = error.localizedDescription }
    }
    func prepareUpload(_ name: String, load: @escaping @MainActor () async throws -> Data) {
        guard canAddUpload else { return }
        let api = client, destination = folder, folders = library?.folders ?? []
        busy = true; error = nil
        Task {
            defer { busy = false }
            do {
                let data = try await load()
                try retainDraft(client: api, name: name, data: data, folder: destination, folders: folders)
            } catch { self.error = error.localizedDescription }
        }
    }
    func saveUploadReview(name: String, folder: String?) {
        if importBatch != nil { performImport(refresh: true) { await $0.save(name: name, folder: folder) }; return }
        guard !busy, let draft, let api = draftClient else { return }
        activity("upload_review_save")
        do {
            let request = try draft.request(name: name, folder: folder)
            let destination = try draft.destination(folder)
            if let message = uploads.validation(size: request.size, workspace: api.workspace) { error = message; return }
            self.draft = nil; draftClient = nil
            performUpload(client: api) { await self.uploads.submit(client: $0, request: request, destination: destination) }
        } catch { self.error = error.localizedDescription }
    }
    func cancelUploadReview() {
        if let batch = importBatch {
            let hadReview = batch.draft != nil
            if !busy, batch.cancel() {
                importBatch = nil; importReviewVisible = false; error = nil
                if hadReview { activity("upload_review_cancel") }
                activity("import_cancel"); activity(section, screen: true)
            }
            return
        }
        guard !busy, draft != nil else { return }
        draft = nil; draftClient = nil; error = nil
        activity("upload_review_cancel"); activity(section, screen: true)
    }
    func rename(_ item: ZenbeelKit.LibraryItem, name: String) { perform { try await $0.rename(item.id, name: name) } }
    func move(_ item: ZenbeelKit.LibraryItem, folder: String?) { perform { try await $0.move(item.id, folder: folder) } }
    func trash(_ item: ZenbeelKit.LibraryItem) { perform { try await $0.trash(item.id) } }
    func restore(_ item: ZenbeelKit.LibraryItem) { perform { try await $0.restore(item.id) } }
    func open(_ item: ZenbeelKit.LibraryItem) {
        activity("open_item")
        if item.isFolder && section != "trash" { folder = item.id; search = ""; refresh() }
    }
    func importFile(_ url: URL) { importFiles([url]) }
    func importFiles(_ urls: [URL]) {
        guard !urls.isEmpty, canAddUpload else { return }
        do {
            importBatch = try ImportBatch(sources: urls, client: client, transfers: uploads, folder: folder, folders: library?.folders ?? []) { url in
                try await Task.detached(priority: .userInitiated) {
                    let access = url.startAccessingSecurityScopedResource()
                    defer { if access { url.stopAccessingSecurityScopedResource() } }
                    return try ImportFile.read(url)
                }.value
            }
            importReviewVisible = true; activity("import_batch")
            performImport { await $0.review() }
        } catch { self.error = error.localizedDescription }
    }
    private func performImport(refresh: Bool = false, _ action: @escaping @MainActor (ImportBatch<URL>) async -> Bool) {
        guard !busy, let batch = importBatch else { return }
        busy = true; error = nil
        Task {
            defer { busy = false }
            _ = await action(batch)
            if !batch.hasRemaining { importBatch = nil; importReviewVisible = false }
            if refresh, uploads.state.phase == .saved {
                do { library = try await client.library(folder: folder, search: search, trash: section == "trash") }
                catch { self.error = "Saved, but the library could not refresh. Use Refresh to update the list." }
            }
        }
    }
    func skipImport() { performImport { await $0.skip() } }
    func continueImport() {
        guard !busy, importBatch != nil else { return }
        importReviewVisible = true; activity("import_continue"); performImport { await $0.review() }
    }
    func pauseImport() {
        if !busy, importBatch != nil { importReviewVisible = false; activity("import_pause") }
    }
    func clearReviewError() { error = nil; importBatch?.clearError() }
    func rememberImportReview(_ reviewed: UploadDraft, name: String, folder: String?) {
        do { _ = try importBatch?.edit(reviewed, name: name, folder: folder); error = nil }
        catch { self.error = error.localizedDescription }
    }
    func readText(_ item: ZenbeelKit.LibraryItem) {
        guard !busy, !item.isFolder, item.trashedAt == nil else { return }
        busy = true; error = nil; preview = nil
        let api = client
        Task {
            defer { busy = false }
            await api.activity("preview_open")
            do {
                preview = try await api.preview(item.id)
                await api.activity("text_preview", screen: true)
            } catch is CancellationError { }
            catch {
                self.error = error.localizedDescription
                await api.activity("preview_failed")
            }
        }
    }
    func closePreview() {
        guard preview != nil else { return }
        preview = nil
        activity("preview_close"); activity(section, screen: true)
    }
    func download(_ item: ZenbeelKit.LibraryItem) {
        guard !busy else { return }
        busy = true; error = nil; activity("share")
        Task {
            defer { busy = false }
            do { share = try SharePayload(name: item.name, data: await client.download(item.id)) }
            catch { self.error = error.localizedDescription }
        }
    }
}
