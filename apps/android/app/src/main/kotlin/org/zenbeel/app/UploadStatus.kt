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
                UploadPhase.UPLOADING -> "Uploading"
                UploadPhase.FAILED -> "Upload not confirmed"
                else -> "Saved"
            }, style = MaterialTheme.typography.titleMedium, modifier = Modifier.testTag("upload_status"))
            Text("${state.name} · ${state.destination}", maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (state.phase == UploadPhase.UPLOADING) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (state.phase == UploadPhase.FAILED) {
                Text(state.message ?: "Check the connection and choose Retry.", style = MaterialTheme.typography.bodySmall)
                Text("Keep the app open to retry.", style = MaterialTheme.typography.bodySmall)
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Button(model::retryUpload, enabled = !model.busy, modifier = Modifier.testTag("retry_upload")) { Text("Retry") }
                    TextButton({ confirmingDiscard = true }, enabled = !model.busy, modifier = Modifier.testTag("discard_upload")) { Text("Discard local copy") }
                }
            }
            if (state.phase == UploadPhase.SAVED) TextButton(model::dismissUpload, enabled = !model.busy, modifier = Modifier.testTag("dismiss_upload")) { Text("Dismiss") }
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
