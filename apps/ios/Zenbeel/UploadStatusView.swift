// SPDX-License-Identifier: MIT OR Apache-2.0
import SwiftUI
import ZenbeelKit

struct UploadStatusView: View {
    let state: UploadState
    @ObservedObject var model: LibraryModel
    @State private var confirmingDiscard = false
    private var title: String {
        switch state.phase {
        case .idle: ""
        case .queued: "Queued"
        case .uploading: "Uploading"
        case .failed: "Upload not confirmed"
        case .blocked: "Upload recovery unavailable"
        case .saved: "Saved"
        }
    }
    var body: some View {
        if state.phase != .idle {
            VStack(alignment: .leading, spacing: 5) {
                Text(title)
                    .font(.headline).accessibilityIdentifier("upload_status")
                if !state.name.isEmpty { Text("\(state.name) · \(state.destination)").font(.subheadline).lineLimit(1) }
                if state.phase == .uploading { ProgressView().frame(maxWidth: .infinity, alignment: .leading) }
                if let message = state.message { Text(message).font(.caption).accessibilityIdentifier("upload_message") }
                if state.phase == .failed || state.phase == .queued || state.phase == .blocked {
                    if state.phase == .failed {
                        Text(state.durable ? "Saved on this device. You can close the app and retry later." : "Keep the app open until the local copy can be saved.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    HStack {
                        if state.phase == .blocked {
                            Button("Retry recovery") { model.recoverUpload(retry: true) }.buttonStyle(.borderedProminent).accessibilityIdentifier("retry_recovery")
                        } else {
                            Button("Retry") { model.retryUpload() }.buttonStyle(.borderedProminent).accessibilityIdentifier("retry_upload")
                        }
                        Button("Discard local copy") { confirmingDiscard = true }.accessibilityIdentifier("discard_upload")
                    }.disabled(model.busy)
                }
                if state.phase == .saved {
                    if state.cleanupPending {
                        Button("Remove local copy") { model.cleanupUpload() }.accessibilityIdentifier("cleanup_upload").disabled(model.busy)
                    } else {
                        Button("Dismiss") { model.dismissUpload() }.accessibilityIdentifier("dismiss_upload").disabled(model.busy)
                    }
                }
            }.frame(maxWidth: .infinity, alignment: .leading).padding(12)
                .background(.background, in: RoundedRectangle(cornerRadius: 14)).padding(.horizontal).padding(.vertical, 8)
                .alert("Discard local copy?", isPresented: $confirmingDiscard) {
                    Button("Cancel", role: .cancel) { model.activity("cancel") }.accessibilityIdentifier("cancel_discard_upload")
                    Button("Discard local copy", role: .destructive) { model.discardUpload() }.accessibilityIdentifier("confirm_discard_upload")
                } message: {
                    Text("This forgets the copy kept for Retry. The file may already be saved on your server; discarding does not delete it. Refresh the library to check.")
                }
        }
    }
}
