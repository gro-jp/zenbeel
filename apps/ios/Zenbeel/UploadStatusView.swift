// SPDX-License-Identifier: MIT OR Apache-2.0
import SwiftUI
import ZenbeelKit

struct UploadStatusView: View {
    let state: UploadState
    @ObservedObject var model: LibraryModel
    @State private var confirmingDiscard = false
    var body: some View {
        if state.phase != .idle {
            VStack(alignment: .leading, spacing: 5) {
                Text(state.phase == .uploading ? "Uploading" : state.phase == .failed ? "Upload not confirmed" : "Saved")
                    .font(.headline).accessibilityIdentifier("upload_status")
                Text("\(state.name) · \(state.destination)").font(.subheadline).lineLimit(1)
                if state.phase == .uploading { ProgressView().frame(maxWidth: .infinity, alignment: .leading) }
                if state.phase == .failed {
                    Text(state.message ?? "Check the connection and choose Retry.").font(.caption)
                    Text("Keep the app open to retry.").font(.caption).foregroundStyle(.secondary)
                    HStack {
                        Button("Retry") { model.retryUpload() }.buttonStyle(.borderedProminent).accessibilityIdentifier("retry_upload")
                        Button("Discard local copy") { confirmingDiscard = true }.accessibilityIdentifier("discard_upload")
                    }.disabled(model.busy)
                }
                if state.phase == .saved {
                    Button("Dismiss") { model.dismissUpload() }.accessibilityIdentifier("dismiss_upload").disabled(model.busy)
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
