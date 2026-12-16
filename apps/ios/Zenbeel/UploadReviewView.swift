// SPDX-License-Identifier: MIT OR Apache-2.0
import SwiftUI
import ZenbeelKit

struct UploadReviewView: View {
    let draft: UploadDraft
    @ObservedObject var model: LibraryModel
    @State private var name: String
    @State private var destination: String?
    @FocusState private var editingName: Bool

    init(draft: UploadDraft, model: LibraryModel) {
        self.draft = draft; self.model = model
        _name = State(initialValue: model.importBatch?.reviewName ?? draft.name)
        _destination = State(initialValue: model.importBatch == nil ? draft.folder : model.importBatch?.reviewFolder)
    }

    private func choose(_ folder: String?) {
        destination = folder; editingName = false
        model.rememberImportReview(draft, name: name, folder: folder); model.clearReviewError(); model.activity("upload_destination")
    }

    var body: some View {
        NavigationStack {
            Form {
                if let batch = model.importBatch {
                    Section {
                        Text("File \(batch.position) of \(batch.total)").accessibilityIdentifier("import_progress")
                        Text("Selections that have not been saved are lost when the app closes.").font(.footnote)
                    }
                }
                Section {
                    Text("Choose a name and where to save this file.").accessibilityIdentifier("upload_review")
                    HStack {
                        TextField("File name", text: $name).textInputAutocapitalization(.never).autocorrectionDisabled()
                            .focused($editingName).submitLabel(.done).onSubmit { editingName = false }
                            .accessibilityIdentifier("review_name").onChange(of: name) { _, _ in
                                model.rememberImportReview(draft, name: name, folder: destination); model.clearReviewError()
                            }
                        if !name.isEmpty {
                            Button { name = ""; model.activity("clear_name") } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary) }
                                .buttonStyle(.borderless).accessibilityLabel("Clear name").accessibilityIdentifier("review_clear_name")
                        }
                    }
                }
                Section("Destination") {
                    Menu {
                        Button("All files") { choose(nil) }.accessibilityIdentifier("review_root")
                        ForEach(draft.folders) { folder in
                            Button(folder.name) { choose(folder.id) }.accessibilityIdentifier("review_folder_\(folder.id)")
                        }
                    } label: {
                        HStack {
                            Text((try? draft.destination(destination)) ?? "All files").lineLimit(1).accessibilityIdentifier("review_destination_name")
                            Spacer()
                            Image(systemName: "chevron.up.chevron.down")
                        }
                    }.accessibilityIdentifier("review_destination")
                }
                Section {
                    Text(ByteCountFormatter.string(fromByteCount: Int64(draft.size), countStyle: .file)).foregroundStyle(.secondary)
                    if let error = model.importBatch?.error ?? model.error { Text(error).foregroundStyle(.red).accessibilityIdentifier("review_error") }
                }
                if model.importBatch != nil {
                    Section {
                        Button("Skip", action: model.skipImport).accessibilityIdentifier("skip_import").disabled(model.busy)
                        Button("Review later", action: model.pauseImport).accessibilityIdentifier("pause_import").disabled(model.busy)
                    }
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle("Review upload")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(model.importBatch == nil ? "Cancel" : "Cancel remaining") { model.cancelUploadReview() }.accessibilityIdentifier("cancel_upload_review").disabled(model.busy)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { model.saveUploadReview(name: name, folder: destination) }.accessibilityIdentifier("save_upload_review")
                        .disabled(model.busy || name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }.presentationDetents([.large])
    }
}

struct ImportBatchReviewView: View {
    @ObservedObject var model: LibraryModel
    var body: some View {
        Group {
            if let batch = model.importBatch {
                if let draft = batch.draft {
                    UploadReviewView(draft: draft, model: model).id(draft.id)
                } else {
                    NavigationStack {
                        Form {
                            Text("File \(batch.position) of \(batch.total)").accessibilityIdentifier("import_progress")
                            if model.busy { ProgressView("Reading file") }
                            if let error = batch.error { Text(error).foregroundStyle(.red).accessibilityIdentifier("review_error") }
                            Button("Retry reading", action: model.continueImport).accessibilityIdentifier("retry_import_read").disabled(model.busy)
                            Button("Skip", action: model.skipImport).accessibilityIdentifier("skip_import").disabled(model.busy)
                            Button("Review later", action: model.pauseImport).accessibilityIdentifier("pause_import").disabled(model.busy)
                        }.navigationTitle("Review upload")
                            .toolbar { ToolbarItem(placement: .cancellationAction) {
                                Button("Cancel remaining", action: model.cancelUploadReview).accessibilityIdentifier("cancel_upload_review").disabled(model.busy)
                            } }
                    }
                }
            }
        }.interactiveDismissDisabled(model.busy)
    }
}
