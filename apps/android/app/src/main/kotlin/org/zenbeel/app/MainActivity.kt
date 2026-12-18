// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import android.Manifest
import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import org.zenbeel.core.LibraryItem

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { MaterialTheme(colorScheme = lightColorScheme(primary = Color(0xff1c5145), background = Color(0xfff6f5ee))) { ZenbeelScreen() } }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable fun ZenbeelScreen(model: LibraryModel = viewModel()) {
    val upload by model.uploads.state.collectAsState()
    val transfers by model.uploads.items.collectAsState()
    val context = LocalContext.current
    var editor by remember { mutableStateOf<String?>(null) }
    var selected by remember { mutableStateOf<LibraryItem?>(null) }
    var name by remember { mutableStateOf("") }
    var note by remember { mutableStateOf("") }
    var scanner by remember { mutableStateOf(false) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments(), model::importFiles)
    val photo = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { it?.let(model::importFile) }
    val camera = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        if (it) scanner = true else model.error = "Camera access is needed to scan a document. You can still import files and photos."
    }
    LaunchedEffect(model.share) {
        model.share?.let { payload ->
            val uri = ExportProvider.add(payload)
            context.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).apply {
                type = payload.mime; putExtra(Intent.EXTRA_STREAM, uri); addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                clipData = android.content.ClipData.newUri(context.contentResolver, payload.name, uri)
            }, "Share a copy"))
            model.share = null
        }
    }
    if (scanner) {
        LaunchedEffect(Unit) { model.activity("scanner", screen = true) }
        CameraScreen(
            onCancel = { scanner = false; model.activity(model.section, screen = true) },
            onScan = { bytes -> scanner = false; model.activity(model.section, screen = true); model.reviewUpload("Scan-${System.currentTimeMillis()}.pdf", bytes) },
            onError = { model.error = it; scanner = false; model.activity("scan_error"); model.activity(model.section, screen = true) },
            onActivity = { model.activity(it) },
        )
        return
    }
    BoxWithConstraints(Modifier.fillMaxSize().semantics { testTagsAsResourceId = true }) {
        val wide = maxWidth >= 700.dp
        Row {
            if (wide) NavigationRail(Modifier.width(160.dp).fillMaxHeight()) {
                Text("Zenbeel", style = MaterialTheme.typography.headlineMedium, modifier = Modifier.padding(16.dp))
                listOf("library" to "Library", "transfers" to "Transfers", "trash" to "Trash", "settings" to "Workspace").forEach { (key, title) ->
                    NavigationRailItem(selected = model.section == key, onClick = { model.navigate(key) }, icon = { Text(title.take(1)) }, label = { Text(title) }, modifier = Modifier.testTag("${key}_tab"), enabled = !model.busy)
                }
            }
            Scaffold(
                modifier = Modifier.weight(1f),
                topBar = { TopAppBar(title = { Text(if (model.section == "settings") "Workspace" else if (model.section == "trash") "Trash" else if (model.section == "transfers") "Transfers" else model.library?.parent?.name ?: "Your library") }) },
                bottomBar = {
                    if (!wide) NavigationBar {
                        listOf("library" to "Library", "transfers" to "Transfers", "trash" to "Trash", "settings" to "Workspace").forEach { (key, title) ->
                            NavigationBarItem(selected = model.section == key, onClick = { model.navigate(key) }, icon = { Text(title.take(1)) }, label = { Text(title) }, modifier = Modifier.testTag("${key}_tab"), enabled = !model.busy)
                        }
                    }
                },
            ) { padding ->
                Column(Modifier.padding(padding).fillMaxSize()) {
                    if (model.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                    UploadStatus(upload, model)
                    model.importReview?.let { batch ->
                        if (!model.importReviewVisible) Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text("${batch.remaining} files still to review", Modifier.weight(1f).testTag("pending_import"))
                            TextButton(model::continueImport, enabled = !model.busy, modifier = Modifier.testTag("continue_import")) { Text("Continue") }
                            TextButton(model::cancelUploadReview, enabled = !model.busy, modifier = Modifier.testTag("cancel_import")) { Text("Cancel remaining") }
                        }
                    }
                    model.error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(16.dp).testTag("error_message")) }
                    if (model.section == "settings") {
                        Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
                            Text("Local workspace", style = MaterialTheme.typography.titleLarge)
                            OutlinedTextField(value = model.address, onValueChange = { model.address = it }, label = { Text("Workspace URL") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri), singleLine = true, modifier = Modifier.fillMaxWidth().testTag("workspace_url"))
                            Button(model::connect, enabled = !model.busy && !model.hasUnconfirmedWork, modifier = Modifier.testTag("connect_workspace")) { Text("Connect") }
                            Text("For an emulator or USB device, forward port 7140 with adb reverse tcp:7140 tcp:7140. Remote authentication will arrive with Keycloak.")
                            Text("After Save, up to 5 pending files (50 MiB total) are encrypted on this device. Open Transfers to resume, retry or discard individual copies. Reopening never sends them automatically. Finish all pending transfers before changing workspaces. Unsaved drafts are lost when the app closes.")
                            Text("Zenbeel · MIT OR Apache-2.0", style = MaterialTheme.typography.bodySmall)
                        }
                    } else if (model.section == "transfers") {
                        TransfersView(transfers, model)
                    } else {
                        Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedTextField(model.search, { model.search = it }, modifier = Modifier.weight(1f).testTag("search_input"), label = { Text("Search filenames") }, singleLine = true, keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search), keyboardActions = KeyboardActions(onSearch = { model.activity("search"); model.refresh() }))
                            TextButton({ model.activity("search"); model.refresh() }, enabled = !model.busy, modifier = Modifier.testTag("search_button")) { Text("Search") }
                            TextButton({ model.activity("refresh"); model.refresh() }, enabled = !model.busy, modifier = Modifier.testTag("refresh")) { Text("↻") }
                        }
                        if (model.section == "library") Row(Modifier.horizontalScroll(rememberScrollState()).padding(12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            if (model.folder != null) OutlinedButton({ model.folder = null; model.refresh() }, modifier = Modifier.testTag("all_files")) { Text("All files") }
                            Button({ name = ""; note = ""; editor = "note"; model.activity("new_note") }, enabled = model.canAddUpload, modifier = Modifier.testTag("new_note")) { Text("New note") }
                            if (model.folder == null) OutlinedButton({ name = ""; editor = "folder"; model.activity("new_folder") }, enabled = !model.busy, modifier = Modifier.testTag("new_folder")) { Text("Folder") }
                            OutlinedButton({ model.activity("import_file"); picker.launch(arrayOf("*/*")) }, enabled = model.canAddUpload, modifier = Modifier.testTag("import_file")) { Text("Import files") }
                            OutlinedButton({ model.activity("import_photo"); photo.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) }, enabled = model.canAddUpload, modifier = Modifier.testTag("import_photo")) { Text("Photo") }
                            OutlinedButton({ model.activity("scan"); camera.launch(Manifest.permission.CAMERA) }, enabled = model.canAddUpload, modifier = Modifier.testTag("scan_document")) { Text("Scan") }
                        }
                        LazyColumn(Modifier.weight(1f), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            if (model.library?.items?.isEmpty() == true) item {
                                Text(if (model.section == "trash") "Trash is empty" else "Room for your files", style = MaterialTheme.typography.headlineSmall, modifier = Modifier.padding(vertical = 30.dp))
                            }
                            items(model.library?.items ?: emptyList(), key = { it.id }) { item ->
                                ElevatedCard(Modifier.fillMaxWidth()) {
                                    Row(Modifier.padding(12.dp)) {
                                        Column(Modifier.weight(1f).testTag("item_${item.name}").clickable(enabled = !model.busy) {
                                            if (item.isFolder && model.section != "trash") model.open(item) else { selected = item; model.activity("open_item") }
                                        }.padding(8.dp)) {
                                            Text(item.name, style = MaterialTheme.typography.titleMedium)
                                            Text(if (item.isFolder) "Folder" else android.text.format.Formatter.formatShortFileSize(context, item.byteSize), style = MaterialTheme.typography.bodySmall)
                                        }
                                        if (item.isFolder && model.section != "trash") TextButton({ selected = item; model.activity("open_item") }, modifier = Modifier.testTag("actions_${item.name}")) { Text("⋯") }
                                    }
                                }
                            }
                        }
                        Text("${model.library?.totalFiles ?: 0} files · encrypted originals · up to 25 MiB", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(16.dp))
                    }
                }
            }
        }
    }
    selected?.let { item ->
        if (editor == null) AlertDialog(modifier = Modifier.semantics { testTagsAsResourceId = true }, onDismissRequest = { selected = null }, title = { Text(item.name) }, text = {
            Column {
                if (model.section == "trash") TextButton({ model.restore(item); selected = null }, modifier = Modifier.testTag("restore_item")) { Text("Restore") }
                else {
                    TextButton({ name = item.name; editor = "rename" }, modifier = Modifier.testTag("rename_item")) { Text("Rename") }
                    if (!item.isFolder) {
                        TextButton({ model.readText(item); selected = null }, modifier = Modifier.testTag("preview_item")) { Text("Read text") }
                        TextButton({ editor = "move" }, modifier = Modifier.testTag("move_item")) { Text("Move") }
                        TextButton({ model.download(item); selected = null }, modifier = Modifier.testTag("share_item")) { Text("Download / Share") }
                    }
                    TextButton({ model.trash(item); selected = null }, modifier = Modifier.testTag("trash_item")) { Text("Move to Trash") }
                }
            }
        }, confirmButton = { TextButton({ selected = null; model.activity("cancel") }) { Text("Cancel") } })
    }
    editor?.let { mode ->
        AlertDialog(modifier = Modifier.semantics { testTagsAsResourceId = true }, onDismissRequest = { editor = null; selected = null }, title = { Text(when (mode) { "note" -> "New note"; "folder" -> "New folder"; "move" -> "Move file"; else -> "Rename" }) }, text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (mode == "move") {
                    TextButton({ selected?.let { model.move(it, null) }; selected = null; editor = null }, modifier = Modifier.testTag("move_root")) { Text("All files") }
                    model.library?.folders?.forEach { folder -> TextButton({ selected?.let { model.move(it, folder.id) }; selected = null; editor = null }, modifier = Modifier.testTag("destination_${folder.name}")) { Text(folder.name) } }
                } else {
                    OutlinedTextField(name, { name = it }, label = { Text("Name") }, singleLine = true, modifier = Modifier.testTag("name_input"))
                    if (mode == "note") OutlinedTextField(note, { note = it }, label = { Text("Note text") }, minLines = 4, modifier = Modifier.testTag("note_body"))
                    model.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                }
            }
        }, dismissButton = { TextButton({ editor = null; selected = null; model.activity("cancel") }) { Text("Cancel") } }, confirmButton = {
            if (mode != "move") TextButton({
                val accepted = when (mode) {
                    "note" -> model.upload(name, note.toByteArray())
                    "folder" -> { model.createFolder(name); true }
                    else -> { selected?.let { model.rename(it, name) }; true }
                }
                if (accepted) { editor = null; selected = null }
            }, enabled = name.isNotBlank(), modifier = Modifier.testTag(if (mode == "note") "save_note" else "save_name")) { Text("Save") }
        })
    }
    model.draft?.let { UploadReview(it, model) }
    model.preview?.let { TextPreviewView(it, model::closePreview) }
    if (model.importReviewVisible) model.importReview?.let { UploadReview(it.draft, model, it) }
}
