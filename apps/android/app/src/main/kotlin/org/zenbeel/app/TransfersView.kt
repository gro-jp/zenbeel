// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import org.zenbeel.core.TransferItem
import org.zenbeel.core.UploadPhase

@Composable fun TransfersView(items: List<TransferItem>, model: LibraryModel) {
    val context = LocalContext.current
    Column(Modifier.fillMaxSize()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("${model.uploads.pendingCount} pending · ${android.text.format.Formatter.formatShortFileSize(context, model.uploads.pendingBytes)} of 50 MiB",
                style = MaterialTheme.typography.titleMedium, modifier = Modifier.testTag("transfer_count"))
            Text("Up to 5 files, 25 MiB each. Select a transfer to retry or discard its local copy. Resume sends files one at a time and stops if a result cannot be confirmed.", style = MaterialTheme.typography.bodySmall)
            Button(model::resumeTransfers, enabled = !model.busy && model.uploads.pendingCount > 0,
                modifier = Modifier.testTag("resume_transfers")) { Text("Resume transfers") }
        }
        LazyColumn(Modifier.weight(1f), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (items.isEmpty()) item { Text("No pending transfers. Import a file or create a note in Library.") }
            items(items, key = { it.id }) { item ->
                ElevatedCard(Modifier.fillMaxWidth().testTag("transfer_${item.entry.name}")
                    .clickable(enabled = !model.busy) { model.selectTransfer(item.id) }) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        Text(item.entry.name, style = MaterialTheme.typography.titleMedium)
                        Text(item.entry.destination, style = MaterialTheme.typography.bodySmall)
                        Text(when (item.state.phase) {
                            UploadPhase.QUEUED -> "Queued"
                            UploadPhase.UPLOADING -> "Uploading"
                            UploadPhase.FAILED -> "Upload not confirmed"
                            UploadPhase.BLOCKED -> "Recovery unavailable"
                            UploadPhase.SAVED -> if (item.state.cleanupPending) "Saved · local cleanup needed" else "Saved"
                            UploadPhase.IDLE -> "Ready"
                        }, style = MaterialTheme.typography.labelLarge)
                    }
                }
            }
        }
    }
}
