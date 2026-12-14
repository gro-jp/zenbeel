// SPDX-License-Identifier: MIT OR Apache-2.0
import SwiftUI
import ZenbeelKit

struct UploadReviewView: View {
    let draft: UploadDraft
    @ObservedObject var model: LibraryModel
    @State private var name: String
    @State private var destination: String?

    init(draft: UploadDraft, model: LibraryModel) {
        self.draft = draft; self.model = model
        _name = State(initialValue: draft.name)
        _destination = State(initialValue: draft.folder)
    }

    private func choose(_ folder: String?) {
        destination = folder; model.error = nil; model.activity("upload_destination")
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text("Choose a name and where to save this file.").accessibilityIdentifier("upload_review")
                    HStack {
                        TextField("File name", text: $name).textInputAutocapitalization(.never).autocorrectionDisabled()
                            .accessibilityIdentifier("review_name").onChange(of: name) { _, _ in model.error = nil }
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
                    if let error = model.error { Text(error).foregroundStyle(.red).accessibilityIdentifier("review_error") }
                }
            }
            .navigationTitle("Review upload")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { model.cancelUploadReview() }.accessibilityIdentifier("cancel_upload_review").disabled(model.busy)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { model.saveUploadReview(name: name, folder: destination) }.accessibilityIdentifier("save_upload_review")
                        .disabled(model.busy || name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }.presentationDetents([.large])
    }
}
