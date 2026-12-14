// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.zenbeel.core.UploadDraft

@Composable fun UploadReview(draft: UploadDraft, model: LibraryModel) {
    var name by remember(draft) { mutableStateOf(draft.name) }
    var destination by remember(draft) { mutableStateOf(draft.folder) }
    var choosingFolder by remember(draft) { mutableStateOf(false) }
    fun choose(folder: String?) {
        destination = folder; choosingFolder = false; model.error = null; model.activity("upload_destination")
    }
    AlertDialog(
        modifier = Modifier.semantics { testTagsAsResourceId = true },
        onDismissRequest = model::cancelUploadReview,
        title = { Text("Review upload", Modifier.testTag("upload_review")) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text("Choose a name and where to save this file.")
                OutlinedTextField(name, { name = it; model.error = null }, label = { Text("File name") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth().testTag("review_name"), trailingIcon = {
                        if (name.isNotEmpty()) TextButton({ name = ""; model.error = null; model.activity("clear_name") },
                            modifier = Modifier.testTag("review_clear_name")) { Text("Clear") }
                    })
                Text("Destination", style = MaterialTheme.typography.labelLarge)
                Box {
                    OutlinedButton({ choosingFolder = true }, enabled = !model.busy, modifier = Modifier.testTag("review_destination")) {
                        Text(draft.destination(destination), Modifier.testTag("review_destination_name"), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                    DropdownMenu(expanded = choosingFolder, onDismissRequest = { choosingFolder = false },
                        modifier = Modifier.semantics { testTagsAsResourceId = true }) {
                        DropdownMenuItem(text = { Text("All files") }, onClick = { choose(null) }, modifier = Modifier.testTag("review_root"))
                        draft.folders.forEach { folder ->
                            DropdownMenuItem(text = { Text(folder.name) }, onClick = { choose(folder.id) }, modifier = Modifier.testTag("review_folder_${folder.id}"))
                        }
                    }
                }
                Text(android.text.format.Formatter.formatShortFileSize(LocalContext.current, draft.size.toLong()), style = MaterialTheme.typography.bodySmall)
                model.error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.testTag("review_error")) }
            }
        },
        dismissButton = { TextButton(model::cancelUploadReview, enabled = !model.busy, modifier = Modifier.testTag("cancel_upload_review")) { Text("Cancel") } },
        confirmButton = { TextButton({ model.saveUploadReview(name, destination) }, enabled = name.isNotBlank() && !model.busy,
            modifier = Modifier.testTag("save_upload_review")) { Text("Save") } },
    )
}
