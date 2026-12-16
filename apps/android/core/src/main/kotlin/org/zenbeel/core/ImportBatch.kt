// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex

data class ImportFile(val name: String, val bytes: ByteArray)

/** Temporary selection, read one source at a time. Only Save hands bytes to the
 * encrypted queue; cancelling never removes accepted transfers. */
class ImportBatch<Source>(sources: List<Source>, private val client: LibraryClient,
    private val transfers: TransferSession, private val folder: String? = null,
    folders: List<LibraryItem> = emptyList(), private val load: suspend (Source) -> ImportFile) {
    private var sources = sources.toList()
    private val folders = folders.toList()
    private val mutex = Mutex()
    private var index = 0
    val total = sources.size
    val remaining get() = total - index
    val position get() = minOf(index + 1, total)
    val hasRemaining get() = remaining > 0
    var draft: UploadDraft? = null
        private set
    var error: String? = null
        private set
    var reviewName = ""
        private set
    var reviewFolder: String? = null
        private set
    init {
        if (sources.isEmpty() || sources.size > FileUploadQueue.MAX_FILES || sources.distinct().size != sources.size) {
            throw ClientException("Choose between 1 and 5 different files.")
        }
    }

    suspend fun review(): Boolean = guarded { reviewCurrent() }
    private suspend fun reviewCurrent(): Boolean {
        if (!hasRemaining) return false
        if (draft != null) return true
        error = null
        if (!transfers.canAdd) {
            error = "Resolve pending transfers or free queue capacity, then continue reviewing. Your remaining selection is kept while the app stays open."
            return false
        }
        try {
            val file = load(sources[index])
            draft = UploadDraft(file.name, file.bytes, folder, folders)
            reviewName = file.name; reviewFolder = draft?.folder
            client.activity("upload_review", screen = true)
            return true
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) {
            error = "This file could not be read: ${failure.message ?: "Access unavailable"}. Retry reading, Skip, or Cancel remaining."
            client.activity("import_read_failed")
            return false
        }
    }

    suspend fun save(name: String, destination: String?): Boolean = guarded {
        val reviewed = draft ?: return@guarded false
        if (!hasRemaining) return@guarded false
        error = null
        try {
            val request = reviewed.request(name, destination)
            val label = reviewed.destination(destination)
            transfers.validation(request.size, client.workspace)?.let { error = it; return@guarded false }
            client.activity("upload_review_save")
            transfers.submit(client, request, label)
            // Lost responses and local persistence failures leave ownership with
            // TransferSession, preserving the exact request for explicit Retry.
            if (transfers.items.value.none { it.entry.requestId == request.id }) {
                error = transfers.rejection ?: "The transfer could not accept this file. Review it again."
                return@guarded false
            }
            advance(); reviewCurrent(); true
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) { error = failure.message; false }
    }

    suspend fun skip(): Boolean = guarded {
        if (!hasRemaining) return@guarded false
        client.activity("import_skip")
        advance(); reviewCurrent(); true
    }
    fun cancel(): Boolean {
        if (!mutex.tryLock()) return false
        try { index = total; sources = emptyList(); draft = null; error = null; reviewName = ""; reviewFolder = null; return true }
        finally { mutex.unlock() }
    }
    fun edit(reviewed: UploadDraft, name: String, folder: String?): Boolean {
        if (!mutex.tryLock()) return false
        try {
            if (draft !== reviewed) return false
            reviewed.destination(folder)
            reviewName = name; reviewFolder = folder; error = null
            return true
        } finally { mutex.unlock() }
    }
    fun clearError() { if (!mutex.isLocked) error = null }
    private fun advance() { index++; draft = null; error = null; reviewName = ""; reviewFolder = null; if (!hasRemaining) sources = emptyList() }
    private suspend fun guarded(action: suspend () -> Boolean): Boolean {
        if (!mutex.tryLock()) return false
        try { return action() } finally { mutex.unlock() }
    }
}
