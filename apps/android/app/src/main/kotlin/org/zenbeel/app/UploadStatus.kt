// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.zenbeel.core.UploadPhase
import org.zenbeel.core.UploadState

@Composable fun UploadStatus(state: UploadState, model: LibraryModel) {
    if (state.phase == UploadPhase.IDLE) return
    var confirmingDiscard by remember { mutableStateOf(false) }
    ElevatedCard(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(when (state.phase) {
                UploadPhase.QUEUED -> "Queued"
                UploadPhase.UPLOADING -> "Uploading"
                UploadPhase.FAILED -> "Upload not confirmed"
                UploadPhase.BLOCKED -> "Upload recovery unavailable"
                else -> "Saved"
            }, style = MaterialTheme.typography.titleMedium, modifier = Modifier.testTag("upload_status"))
            if (state.name.isNotEmpty()) Text("${state.name} · ${state.destination}", maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (state.phase == UploadPhase.UPLOADING) LinearProgressIndicator(Modifier.fillMaxWidth())
            state.message?.let { Text(it, style = MaterialTheme.typography.bodySmall, modifier = Modifier.testTag("upload_message")) }
            if (state.phase in setOf(UploadPhase.FAILED, UploadPhase.QUEUED, UploadPhase.BLOCKED)) {
                if (state.phase == UploadPhase.FAILED) Text(
                    if (state.durable) "Saved on this device. You can close the app and retry later." else "Keep the app open until the local copy can be saved.",
                    style = MaterialTheme.typography.bodySmall,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (state.phase == UploadPhase.BLOCKED) {
                        Button({ model.recoverUpload(retry = true) }, enabled = !model.busy, modifier = Modifier.testTag("retry_recovery")) { Text("Retry recovery") }
                    } else Button(model::retryUpload, enabled = !model.busy, modifier = Modifier.testTag("retry_upload")) { Text("Retry") }
                    TextButton({ confirmingDiscard = true }, enabled = !model.busy, modifier = Modifier.testTag("discard_upload")) { Text("Discard local copy") }
                }
            }
            if (state.phase == UploadPhase.SAVED) {
                if (state.cleanupPending) TextButton(model::cleanupUpload, enabled = !model.busy, modifier = Modifier.testTag("cleanup_upload")) { Text("Remove local copy") }
                else TextButton(model::dismissUpload, enabled = !model.busy, modifier = Modifier.testTag("dismiss_upload")) { Text("Dismiss") }
            }
        }
    }
    if (confirmingDiscard) AlertDialog(
        modifier = Modifier.semantics { testTagsAsResourceId = true },
        onDismissRequest = { confirmingDiscard = false; model.activity("cancel") },
        title = { Text("Discard local copy?") },
        text = { Text("This forgets the copy kept for Retry. The file may already be saved on your server; discarding does not delete it. Refresh the library to check.") },
        dismissButton = { TextButton({ confirmingDiscard = false; model.activity("cancel") }, modifier = Modifier.testTag("cancel_discard_upload")) { Text("Cancel") } },
        confirmButton = { TextButton({ confirmingDiscard = false; model.discardUpload() }, modifier = Modifier.testTag("confirm_discard_upload")) { Text("Discard local copy") } },
    )
}
