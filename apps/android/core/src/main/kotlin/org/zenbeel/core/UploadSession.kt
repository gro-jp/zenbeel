// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex

/** One logical upload. Callers cannot mutate the retained bytes between attempts. */
class UploadRequest(rawName: String, bytes: ByteArray, folder: String? = null) {
    val name = InputRules.name(rawName)
    val folder = folder?.let(InputRules::id)?.lowercase()
    val size = bytes.size.also(InputRules::size)
    val id = UUID.randomUUID().toString()
    private val content = bytes.copyOf()
    internal val boundary get() = "Zenbeel-$id"
    internal fun body() = Multipart.file(name, content, folder, boundary)
    internal fun matches(item: LibraryItem) = item.kind == "file" && item.name == name &&
        item.parentId?.lowercase() == folder && item.byteSize == size.toLong() && item.trashedAt == null &&
        runCatching { InputRules.id(item.id) }.isSuccess
}

enum class UploadPhase { IDLE, UPLOADING, FAILED, SAVED }
data class UploadState(
    val phase: UploadPhase = UploadPhase.IDLE, val name: String = "", val destination: String = "All files",
    val message: String? = null, val receipt: LibraryItem? = null,
) {
    val hasPending get() = phase == UploadPhase.UPLOADING || phase == UploadPhase.FAILED
}

/** One in-memory upload, bound to its original workspace until saved or discarded. */
class UploadSession {
    private data class Pending(val client: LibraryClient, val request: UploadRequest)
    private var pending: Pending? = null
    private val mutex = Mutex()
    private val current = MutableStateFlow(UploadState())
    val state = current.asStateFlow()
    val hasPending get() = current.value.hasPending

    suspend fun submit(client: LibraryClient, request: UploadRequest, destination: String = "All files"): Boolean {
        if (!mutex.tryLock()) return false
        try {
            if (pending != null) return false
            pending = Pending(client, request)
            current.value = UploadState(UploadPhase.UPLOADING, request.name, destination)
            return attempt("upload_start")
        } finally { mutex.unlock() }
    }

    suspend fun retry(): Boolean {
        if (!mutex.tryLock()) return false
        try {
            if (pending == null || current.value.phase != UploadPhase.FAILED) return false
            current.value = current.value.copy(phase = UploadPhase.UPLOADING, message = null)
            return attempt("upload_retry")
        } finally { mutex.unlock() }
    }

    private suspend fun attempt(action: String): Boolean {
        val upload = requireNotNull(pending)
        try {
            upload.client.activity(action)
            val receipt = upload.client.upload(upload.request)
            pending = null
            current.value = current.value.copy(phase = UploadPhase.SAVED, message = null, receipt = receipt)
            upload.client.activity("upload_saved")
            return true
        } catch (cancelled: CancellationException) {
            if (current.value.phase != UploadPhase.SAVED) current.value = current.value.copy(
                phase = UploadPhase.FAILED, message = "Upload interrupted. Choose Retry while this app remains open.")
            throw cancelled
        } catch (failure: Exception) {
            if (current.value.phase == UploadPhase.SAVED) return true
            current.value = current.value.copy(phase = UploadPhase.FAILED,
                message = failure.message ?: "Upload not confirmed. Check the connection and choose Retry.")
            upload.client.activity("upload_failed")
            return false
        }
    }

    suspend fun discard(): Boolean {
        if (!mutex.tryLock()) return false
        try {
            if (current.value.phase != UploadPhase.FAILED) return false
            val client = requireNotNull(pending).client
            pending = null; current.value = UploadState()
            client.activity("upload_discard")
            return true
        } finally { mutex.unlock() }
    }

    fun dismiss(): Boolean {
        if (!mutex.tryLock()) return false
        try {
            if (current.value.phase != UploadPhase.SAVED) return false
            current.value = UploadState(); return true
        } finally { mutex.unlock() }
    }
}
