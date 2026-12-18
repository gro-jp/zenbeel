// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import android.app.Application
import android.net.Uri
import android.provider.OpenableColumns
import androidx.core.content.edit
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.zenbeel.core.ImportBatch
import org.zenbeel.core.ImportFile
import org.zenbeel.core.InputRules
import org.zenbeel.core.Library
import org.zenbeel.core.LibraryClient
import org.zenbeel.core.LibraryItem
import org.zenbeel.core.TextPreview
import org.zenbeel.core.UploadPhase
import org.zenbeel.core.UploadRequest
import org.zenbeel.core.TransferSession
import org.zenbeel.core.UploadDraft

data class ImportReviewState(val draft: UploadDraft?, val position: Int, val total: Int, val remaining: Int, val error: String?)

class LibraryModel(application: Application) : AndroidViewModel(application) {
    private val preferences = application.getSharedPreferences("workspace", 0)
    var address by mutableStateOf(preferences.getString("url", "http://127.0.0.1:7140")!!)
    private var client = LibraryClient(address)
    val uploads = TransferSession(UploadStorage.queue(application))
    var draft by mutableStateOf<UploadDraft?>(null)
        private set
    private var draftClient: LibraryClient? = null
    var importBatch by mutableStateOf<ImportBatch<Uri>?>(null)
        private set
    var importReview by mutableStateOf<ImportReviewState?>(null)
        private set
    var importReviewVisible by mutableStateOf(false)
        private set
    val hasUnconfirmedWork get() = uploads.hasPending || draft != null || importBatch?.hasRemaining == true
    val canAddUpload get() = !busy && draft == null && importBatch == null && uploads.canAdd
    var library by mutableStateOf<Library?>(null)
    var error by mutableStateOf<String?>(null)
    var busy by mutableStateOf(false)
    var search by mutableStateOf("")
    var folder by mutableStateOf<String?>(null)
    var section by mutableStateOf("library")
    var share by mutableStateOf<SharePayload?>(null)
    var preview by mutableStateOf<TextPreview?>(null)
        private set
    init { recoverUpload() }
    fun recoverUpload(retry: Boolean = false) {
        if (busy) return
        busy = true; error = null
        viewModelScope.launch {
            try {
                if (retry) client.activity("upload_recovery_retry")
                val recovered = uploads.recover()
                uploads.items.value.firstNotNullOfOrNull { it.entry.workspace }?.let {
                    address = it; client = LibraryClient(it)
                    preferences.edit { putString("url", it) }
                    library = null; folder = null; search = ""
                }
                if (!recovered) client.activity("upload_recovery_failed")
                else if (uploads.state.value.durable) client.activity("upload_recovered")
                if (!retry) client.activity("library", screen = true)
                library = client.library(folder, search, section == "trash")
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { error = failure.message ?: "The library could not refresh. Your retained upload was kept." }
            finally { busy = false }
        }
    }
    fun activity(name: String, screen: Boolean = false) { viewModelScope.launch { client.activity(name, screen) } }
    fun navigate(destination: String) {
        closePreview()
        section = destination; folder = null; search = ""; activity(destination, true)
        if (destination == "library" || destination == "trash") refresh()
    }
    fun connect() {
        if (busy || hasUnconfirmedWork) return
        closePreview()
        try {
            client = LibraryClient(address)
            preferences.edit { putString("url", address) }
            library = null; folder = null; search = ""; activity("connect"); refresh()
        } catch (failure: Exception) { error = failure.message }
    }
    fun refresh() = perform { }
    private fun perform(operation: suspend (LibraryClient) -> Unit) {
        if (busy) return
        busy = true; error = null
        viewModelScope.launch {
            try { operation(client); library = client.library(folder, search, section == "trash") }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { error = failure.message ?: "The operation failed. Refresh before retrying." }
            finally { busy = false }
        }
    }
    fun createFolder(name: String) = perform { it.createFolder(name) }
    fun upload(name: String, bytes: ByteArray): Boolean {
        if (!canAddUpload) return false
        val request = try { UploadRequest(name, bytes, folder) }
        catch (failure: Exception) { error = failure.message; return false }
        uploads.validation(request.size, client.workspace)?.let { error = it; return false }
        val destination = library?.parent?.name ?: "All files"
        performUpload { uploads.submit(it, request, destination) }
        return true
    }
    private fun performUpload(api: LibraryClient = client, operation: suspend (LibraryClient) -> Boolean) {
        if (busy) return
        busy = true; error = null
        viewModelScope.launch {
            try {
                if (operation(api) && uploads.state.value.phase == UploadPhase.SAVED) {
                    try { library = api.library(folder, search, section == "trash") }
                    catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: Exception) { error = "Saved, but the library could not refresh. Use Refresh to update the list." }
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { error = failure.message }
            finally { busy = false }
        }
    }
    fun retryUpload() {
        if (uploads.state.value.phase in setOf(UploadPhase.FAILED, UploadPhase.QUEUED)) performUpload { uploads.retry() }
    }
    fun resumeTransfers() = performUpload { uploads.resume() }
    fun selectTransfer(key: String) {
        if (busy) return
        uploads.select(key); activity("transfer_select")
    }
    fun discardUpload() {
        val blocked = uploads.state.value.phase == UploadPhase.BLOCKED
        if (blocked || uploads.state.value.phase in setOf(UploadPhase.FAILED, UploadPhase.QUEUED)) performUpload {
            val removed = uploads.discard()
            if (blocked) it.activity("upload_discard")
            removed
        }
    }
    fun cleanupUpload() {
        if (uploads.state.value.phase == UploadPhase.SAVED && uploads.state.value.cleanupPending) performUpload { uploads.cleanup() }
    }
    fun dismissUpload() {
        if (uploads.dismiss()) activity("upload_dismiss")
    }
    private fun retainDraft(api: LibraryClient, name: String, bytes: ByteArray, destination: String?, folders: List<LibraryItem>) {
        val reviewed = UploadDraft(name, bytes, destination, folders)
        draftClient = api; draft = reviewed
        viewModelScope.launch { api.activity("upload_review", screen = true) }
    }
    fun reviewUpload(name: String, bytes: ByteArray) {
        if (!canAddUpload) return
        error = null
        try { retainDraft(client, name, bytes, folder, library?.folders ?: emptyList()) }
        catch (failure: Exception) { error = failure.message }
    }
    fun saveUploadReview(name: String, destination: String?) {
        if (importBatch != null) { performImport(refresh = true) { it.save(name, destination) }; return }
        if (busy) return
        val reviewed = draft ?: return
        val api = draftClient ?: return
        activity("upload_review_save")
        try {
            val request = reviewed.request(name, destination)
            val label = reviewed.destination(destination)
            uploads.validation(request.size, api.workspace)?.let { error = it; return }
            draft = null; draftClient = null
            performUpload(api) { uploads.submit(it, request, label) }
        } catch (failure: Exception) { error = failure.message }
    }
    fun cancelUploadReview() {
        importBatch?.let { batch ->
            val hadReview = batch.draft != null
            if (!busy && batch.cancel()) {
                importBatch = null; importReview = null; importReviewVisible = false; error = null
                if (hadReview) activity("upload_review_cancel")
                activity("import_cancel"); activity(section, screen = true)
            }
            return
        }
        if (busy || draft == null) return
        draft = null; draftClient = null; error = null
        activity("upload_review_cancel"); activity(section, screen = true)
    }
    fun rename(item: LibraryItem, name: String) = perform { it.rename(item.id, name) }
    fun move(item: LibraryItem, destination: String?) = perform { it.move(item.id, destination) }
    fun trash(item: LibraryItem) = perform { it.trash(item.id) }
    fun restore(item: LibraryItem) = perform { it.restore(item.id) }
    fun open(item: LibraryItem) { activity("open_item"); folder = item.id; search = ""; refresh() }
    fun importFile(uri: Uri) = importFiles(listOf(uri))
    fun importFiles(uris: List<Uri>) {
        if (uris.isEmpty() || !canAddUpload) return
        try {
            val batch = ImportBatch(uris, client, uploads, folder, library?.folders ?: emptyList(), ::readImport)
            importBatch = batch; publishImportReview(batch)
            importReviewVisible = true; activity("import_batch")
            performImport { it.review() }
        } catch (failure: Exception) { error = failure.message }
    }
    private suspend fun readImport(uri: Uri): ImportFile = withContext(Dispatchers.IO) {
        val resolver = getApplication<Application>().contentResolver
        var name = "Import-${System.currentTimeMillis()}.bin"
        resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) {
                cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME).takeIf { it >= 0 }?.let { name = cursor.getString(it) ?: name }
                cursor.getColumnIndex(OpenableColumns.SIZE).takeIf { it >= 0 && !cursor.isNull(it) }?.let {
                    require(cursor.getLong(it) <= InputRules.MAX_BYTES) { "Files must be 25 MiB or smaller." }
                }
            }
        }
        val bytes = requireNotNull(resolver.openInputStream(uri)).use { stream ->
            val output = java.io.ByteArrayOutputStream()
            val buffer = ByteArray(8192)
            while (true) {
                val length = stream.read(buffer); if (length < 0) break
                InputRules.size(output.size() + length); output.write(buffer, 0, length)
            }
            output.toByteArray()
        }
        ImportFile(name, bytes)
    }
    private fun performImport(refresh: Boolean = false, action: suspend (ImportBatch<Uri>) -> Boolean) {
        if (busy) return
        val batch = importBatch ?: return
        busy = true; error = null
        viewModelScope.launch {
            try {
                action(batch)
                if (!batch.hasRemaining) { importBatch = null; importReviewVisible = false }
                if (refresh && uploads.state.value.phase == UploadPhase.SAVED) {
                    try { library = client.library(folder, search, section == "trash") }
                    catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: Exception) { error = "Saved, but the library could not refresh. Use Refresh to update the list." }
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { error = failure.message }
            finally { publishImportReview(batch); busy = false }
        }
    }
    private fun publishImportReview(batch: ImportBatch<Uri>) {
        importReview = if (batch.hasRemaining) ImportReviewState(batch.draft, batch.position, batch.total, batch.remaining, batch.error) else null
    }
    fun skipImport() = performImport { it.skip() }
    fun continueImport() {
        if (busy || importBatch == null) return
        importReviewVisible = true; activity("import_continue"); performImport { it.review() }
    }
    fun pauseImport() {
        if (!busy && importBatch != null) { importReviewVisible = false; activity("import_pause") }
    }
    fun clearReviewError() { error = null; importBatch?.clearError(); importReview = importReview?.copy(error = null) }
    fun rememberImportReview(reviewed: UploadDraft, name: String, folder: String?) {
        try { importBatch?.edit(reviewed, name, folder); error = null }
        catch (failure: Exception) { error = failure.message }
    }

    fun readText(item: LibraryItem) {
        if (busy || item.isFolder || item.trashedAt != null) return
        busy = true; error = null; preview = null
        val api = client
        viewModelScope.launch {
            try {
                api.activity("preview_open")
                preview = api.preview(item.id)
                api.activity("text_preview", screen = true)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { error = failure.message; api.activity("preview_failed") }
            finally { busy = false }
        }
    }
    fun closePreview() {
        if (preview == null) return
        preview = null
        activity("preview_close"); activity(section, screen = true)
    }
    fun download(item: LibraryItem) {
        if (busy) return
        busy = true; error = null; activity("share")
        viewModelScope.launch {
            try { share = withContext(Dispatchers.IO) { SharePayload.prepare(item.name, client.download(item.id)) } }
            catch (failure: Exception) { error = failure.message }
            finally { busy = false }
        }
    }
}
