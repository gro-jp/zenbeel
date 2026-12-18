// SPDX-License-Identifier: MIT OR Apache-2.0
import SwiftUI
import PhotosUI
import UniformTypeIdentifiers
import VisionKit
import ZenbeelKit

private enum Editor: String, Identifiable { case folder, note, rename, move; var id: String { rawValue } }

struct LibraryView: View {
    @ObservedObject var model: LibraryModel
    @ObservedObject private var uploads: TransferSession
    @State private var editor: Editor?
    @State private var selected: ZenbeelKit.LibraryItem?
    @State private var showActions = false
    @State private var compactColumn = NavigationSplitViewColumn.detail
    @State private var name = ""
    @State private var note = ""
    @State private var fileImporter = false
    @State private var scanner = false
    @State private var scannedData: Data?
    @State private var photo: PhotosPickerItem?
    @FocusState private var searchFocused: Bool
    @Environment(\.horizontalSizeClass) private var horizontalSize

    init(model: LibraryModel) {
        self.model = model
        uploads = model.uploads
    }

    var body: some View {
        NavigationSplitView(preferredCompactColumn: $compactColumn) {
            VStack(alignment: .leading, spacing: 24) {
                Label("Zenbeel", systemImage: "tray.2.fill").font(.largeTitle.bold()).padding(.top)
                Text("A home for your files.").foregroundStyle(.secondary)
                navigation
                Spacer()
                Label("Local workspace", systemImage: "lock.shield").font(.footnote).foregroundStyle(.secondary)
            }.padding().navigationTitle("")
        } detail: {
            VStack(spacing: 0) {
                if horizontalSize == .compact { HStack { navigation }.padding(.horizontal).padding(.top, 8) }
                UploadStatusView(state: uploads.state, model: model)
                if let batch = model.importBatch, !model.importReviewVisible {
                    HStack {
                        Text("\(batch.remaining) files still to review").accessibilityIdentifier("pending_import")
                        Spacer()
                        Button("Continue", action: model.continueImport).accessibilityIdentifier("continue_import").disabled(model.busy)
                        Button("Cancel remaining", action: model.cancelUploadReview).accessibilityIdentifier("cancel_import").disabled(model.busy)
                    }.font(.callout).padding()
                }
                if let error = model.error {
                    Text(error).font(.callout).foregroundStyle(.red).frame(maxWidth: .infinity, alignment: .leading)
                        .padding().background(.red.opacity(0.06)).accessibilityIdentifier("error_message")
                }
                if model.section == "settings" { settings } else if model.section == "transfers" { transfers } else { library }
            }
            .background(Color(uiColor: .systemGroupedBackground))
            .navigationTitle(model.section == "settings" ? "Workspace" : model.section == "trash" ? "Trash" : model.section == "transfers" ? "Transfers" : model.library?.parent?.name ?? "Your library")
            .toolbar { if model.busy { ProgressView().accessibilityLabel("Working") } }
        }
        .task { model.refresh(); model.activity("library", screen: true) }
        .sheet(item: $editor) { editor in editorView(editor) }
        .sheet(item: $model.share) { ShareSheet(payload: $0) }
        .sheet(item: Binding(get: { model.preview }, set: { value in
            if case nil = value { model.closePreview() }
        })) { preview in
            NavigationStack {
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        Text(verbatim: preview.name).font(.headline).accessibilityIdentifier("preview_name")
                        Text("UTF-8 · \(ByteCountFormatter.string(fromByteCount: preview.byteSize, countStyle: .binary))")
                            .font(.caption).foregroundStyle(.secondary)
                        if preview.text.isEmpty {
                            Text("This file is empty.").accessibilityIdentifier("preview_empty")
                        } else {
                            Text(verbatim: preview.text).font(.system(.body, design: .monospaced))
                                .textSelection(.enabled).accessibilityIdentifier("preview_content")
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading).padding()
                }.navigationTitle("Text preview").navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Close", action: model.closePreview).accessibilityIdentifier("close_preview")
                        }
                    }
            }
        }
        .sheet(isPresented: $scanner, onDismiss: {
            if let data = scannedData {
                scannedData = nil
                model.reviewUpload("Scan-\(Int(Date().timeIntervalSince1970)).pdf", data: data)
            }
        }) {
            DocumentScanner { result in
                scanner = false
                switch result {
                case .success(let data): scannedData = data
                case .failure(let error):
                    if error is CancellationError { model.activity("cancel") }
                    else { model.error = error.localizedDescription }
                }
            }
        }
        .sheet(item: Binding(get: { model.draft }, set: { value in
            if case nil = value { model.cancelUploadReview() }
        })) { draft in UploadReviewView(draft: draft, model: model) }
        .sheet(isPresented: Binding(get: { model.importReviewVisible }, set: { if !$0 { model.pauseImport() } })) {
            ImportBatchReviewView(model: model)
        }
        .fileImporter(isPresented: $fileImporter, allowedContentTypes: [.data], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls): model.importFiles(urls)
            case .failure(let error): model.error = error.localizedDescription
            }
        }
        .onChange(of: photo) { _, photo in
            guard let photo else { return }
            model.activity("import_photo")
            let suffix = photo.supportedContentTypes.first?.preferredFilenameExtension ?? "jpg"
            model.prepareUpload("Photo-\(Int(Date().timeIntervalSince1970)).\(suffix)") {
                guard let data = try await photo.loadTransferable(type: Data.self) else {
                    throw ClientError.invalid("This photo could not be opened.")
                }
                return data
            }
            self.photo = nil
        }
        .confirmationDialog(selected?.name ?? "File", isPresented: $showActions, titleVisibility: .visible) {
            if let item = selected {
                if model.section == "trash" {
                    Button("Restore") { model.restore(item); selected = nil }.accessibilityIdentifier("restore_item")
                } else {
                    Button("Rename") { name = item.name; editor = .rename }.accessibilityIdentifier("rename_item")
                    if !item.isFolder {
                        Button("Read text") { model.readText(item); selected = nil }.accessibilityIdentifier("preview_item")
                        Button("Move") { editor = .move }.accessibilityIdentifier("move_item")
                        Button("Download / Share") { model.download(item); selected = nil }.accessibilityIdentifier("share_item")
                    }
                    Button("Move to Trash", role: .destructive) { model.trash(item); selected = nil }.accessibilityIdentifier("trash_item")
                }
                Button("Cancel", role: .cancel) { model.activity("cancel"); selected = nil }
            }
        }
    }
    @ViewBuilder private var navigation: some View {
        nav("Library", icon: "folder", section: "library")
        nav("Transfers", icon: "arrow.up.doc", section: "transfers")
        nav("Trash", icon: "trash", section: "trash")
        nav("Workspace", icon: "gearshape", section: "settings")
    }
    private func nav(_ title: String, icon: String, section: String) -> some View {
        Button { model.navigate(section); compactColumn = .detail } label: {
            Group {
                if horizontalSize == .compact {
                    VStack(spacing: 4) { Image(systemName: icon); Text(title).font(.caption) }
                } else { Label(title, systemImage: icon) }
            }.font(.subheadline.weight(model.section == section ? .semibold : .regular))
                .padding(8).frame(maxWidth: .infinity, alignment: horizontalSize == .compact ? .center : .leading)
                .background(model.section == section ? Color.accentColor.opacity(0.1) : .clear, in: RoundedRectangle(cornerRadius: 12))
        }.accessibilityIdentifier("\(section)_tab").disabled(model.busy)
    }
    private var transfers: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 8) {
                Text("\(uploads.pendingCount) pending · \(ByteCountFormatter.string(fromByteCount: Int64(uploads.pendingBytes), countStyle: .binary)) of 50 MiB")
                    .font(.headline).accessibilityIdentifier("transfer_count")
                Text("Up to 5 files, 25 MiB each. Select a transfer to retry or discard its local copy. Resume sends files one at a time and stops if a result cannot be confirmed.").font(.caption).foregroundStyle(.secondary)
                Button("Resume transfers") { model.resumeTransfers() }.buttonStyle(.borderedProminent)
                    .disabled(model.busy || uploads.pendingCount == 0).accessibilityIdentifier("resume_transfers")
            }.padding(.horizontal).padding(.top)
            List {
                if uploads.items.isEmpty { Text("No pending transfers. Import a file or create a note in Library.") }
                ForEach(uploads.items) { item in
                    Button { model.selectTransfer(item.id) } label: {
                        VStack(alignment: .leading, spacing: 5) {
                            Text(item.entry.name).font(.headline).foregroundStyle(.primary)
                            Text(item.entry.destination).font(.caption).foregroundStyle(.secondary)
                            Text(transferTitle(item)).font(.subheadline)
                        }.padding(.vertical, 6).frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
                    }.disabled(model.busy).accessibilityIdentifier("transfer_\(item.entry.name)")
                }
            }.listStyle(.insetGrouped)
        }
    }
    private func transferTitle(_ item: TransferItem) -> String {
        switch item.state.phase {
        case .idle: "Ready"
        case .queued: "Queued"
        case .uploading: "Uploading"
        case .failed: "Upload not confirmed"
        case .blocked: "Recovery unavailable"
        case .saved: item.state.cleanupPending ? "Saved · local cleanup needed" : "Saved"
        }
    }
    private var library: some View {
        VStack(spacing: 0) {
            HStack {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField("Search filenames", text: $model.search).textInputAutocapitalization(.never)
                    .autocorrectionDisabled().submitLabel(.search).accessibilityIdentifier("search_input")
                    .focused($searchFocused).onSubmit { searchLibrary() }
                if !model.search.isEmpty {
                    Button { model.search = ""; model.activity("search") } label: { Image(systemName: "xmark.circle.fill") }.accessibilityLabel("Clear search").accessibilityIdentifier("clear_search")
                }
                Button { searchLibrary() } label: { Image(systemName: "arrow.right.circle") }.accessibilityLabel("Search").accessibilityIdentifier("search_button")
                Button { model.activity("refresh"); model.refresh() } label: { Image(systemName: "arrow.clockwise") }.accessibilityLabel("Refresh").accessibilityIdentifier("refresh")
            }.padding().background(.background, in: RoundedRectangle(cornerRadius: 14)).padding()
            if model.section == "library" {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack {
                        if model.folder != nil { Button("All files") { model.folder = nil; model.refresh() }.accessibilityIdentifier("all_files") }
                        Button { name = ""; note = ""; editor = .note; model.activity("new_note") } label: { Label("New note", systemImage: "square.and.pencil") }.accessibilityIdentifier("new_note").disabled(!model.canAddUpload)
                        if model.folder == nil { Button { name = ""; editor = .folder; model.activity("new_folder") } label: { Label("Folder", systemImage: "folder.badge.plus") }.accessibilityIdentifier("new_folder") }
                        Button { fileImporter = true; model.activity("import_file") } label: { Label("Import files", systemImage: "square.and.arrow.up") }.accessibilityIdentifier("import_file").disabled(!model.canAddUpload)
                        PhotosPicker(selection: $photo, matching: .images) { Label("Photo", systemImage: "photo") }.accessibilityIdentifier("import_photo").disabled(!model.canAddUpload)
                        if VNDocumentCameraViewController.isSupported { Button { scanner = true; model.activity("scan") } label: { Label("Scan", systemImage: "doc.viewfinder") }.accessibilityIdentifier("scan_document").disabled(!model.canAddUpload) }
                    }.buttonStyle(.bordered).padding(.horizontal)
                }.padding(.bottom, 10).disabled(model.busy)
            }
            List {
                if model.library?.items.isEmpty == true {
                    ContentUnavailableView(model.section == "trash" ? "Trash is empty" : "Room for your files", systemImage: "tray", description: Text("Import a file or write a note to get started."))
                }
                ForEach(model.library?.items ?? []) { item in
                    HStack {
                        Button {
                            if item.isFolder && model.section != "trash" { model.open(item) }
                            else { selected = item; showActions = true; model.activity("open_item") }
                        } label: {
                            HStack(spacing: 14) {
                                Image(systemName: item.isFolder ? "folder.fill" : "doc.text").font(.title2).foregroundStyle(Color.accentColor)
                                    .frame(width: 36)
                                VStack(alignment: .leading, spacing: 5) {
                                    Text(item.name).font(.body.weight(.medium)).foregroundStyle(.primary)
                                    Text(item.isFolder ? "Folder" : ByteCountFormatter.string(fromByteCount: item.byteSize, countStyle: .file)).font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer()
                            }.padding(.vertical, 7).contentShape(Rectangle())
                        }.accessibilityIdentifier("item_\(item.name)")
                        if item.isFolder && model.section != "trash" {
                            Button { selected = item; showActions = true; model.activity("open_item") } label: { Image(systemName: "ellipsis") }.accessibilityLabel("Actions for \(item.name)").accessibilityIdentifier("actions_\(item.name)")
                        }
                    }.disabled(model.busy)
                }
            }.listStyle(.insetGrouped)
            Text("\(model.library?.totalFiles ?? 0) files · encrypted originals · up to 25 MiB per file")
                .font(.caption).foregroundStyle(.secondary).padding(.bottom, 10)
        }
    }
    private func searchLibrary() {
        searchFocused = false
        model.activity("search")
        model.refresh()
    }
    private var settings: some View {
        Form {
            Section("Local workspace") {
                TextField("http://127.0.0.1:7140", text: $model.address).keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled().accessibilityIdentifier("workspace_url")
                Button("Connect") { model.connect() }.accessibilityIdentifier("connect_workspace").disabled(model.busy || model.hasUnconfirmedWork)
            }
            Section {
                Text("Run Zenbeel on this Mac for the iOS simulator. A physical device needs a secure tunnel to a local endpoint. Remote authentication will arrive with Keycloak.")
                Text("After Save, up to 5 pending files (50 MiB total) are encrypted on this device. Open Transfers to resume, retry or discard individual copies. Reopening never sends them automatically. Finish all pending transfers before changing workspaces. Unsaved drafts are lost when the app closes.")
                Text("Zenbeel · MIT OR Apache-2.0")
            }.font(.callout).foregroundStyle(.secondary)
        }
    }
    private func editorView(_ editor: Editor) -> some View {
        NavigationStack {
            Form {
                if editor == .move {
                    Button("All files") { if let selected { model.move(selected, folder: nil) }; self.editor = nil; selected = nil }.accessibilityIdentifier("move_root")
                    ForEach(model.library?.folders ?? []) { folder in
                        Button(folder.name) { if let selected { model.move(selected, folder: folder.id) }; self.editor = nil; selected = nil }.accessibilityIdentifier("destination_\(folder.name)")
                    }
                } else {
                    HStack {
                        TextField(editor == .folder ? "Folder name" : "File name", text: $name).textInputAutocapitalization(.never).autocorrectionDisabled().accessibilityIdentifier("name_input")
                        if !name.isEmpty {
                            Button { name = ""; model.activity("clear_name") } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary) }
                                .buttonStyle(.borderless).accessibilityLabel("Clear name").accessibilityIdentifier("clear_name")
                        }
                    }
                    if editor == .note { TextEditor(text: $note).frame(minHeight: 180).accessibilityLabel("Note text").accessibilityIdentifier("note_body") }
                    if let error = model.error { Text(error).foregroundStyle(.red) }
                }
            }
            .navigationTitle(editor == .folder ? "New folder" : editor == .note ? "New note" : editor == .move ? "Move file" : "Rename")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { self.editor = nil; selected = nil; model.activity("cancel") } }
                if editor != .move {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Save") {
                            if editor == .folder { model.createFolder(name) }
                            if editor == .note, !model.upload(name, data: Data(note.utf8)) { return }
                            if editor == .rename, let selected { model.rename(selected, name: name) }
                            self.editor = nil; selected = nil
                        }.accessibilityIdentifier(editor == .note ? "save_note" : "save_name").disabled(name.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
        }.presentationDetents([.large])
    }
}
