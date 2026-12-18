// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.nio.ByteBuffer
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex

/** One logical upload. Callers cannot mutate the retained bytes between attempts. */
class UploadRequest private constructor(rawName: String, private val content: UploadContent, folder: String?, requestId: String) {
    constructor(rawName: String, bytes: ByteArray, folder: String? = null) : this(rawName, UploadContent(bytes), folder, UUID.randomUUID().toString())
    val name = InputRules.name(rawName)
    val folder = folder?.let(InputRules::id)?.lowercase()
    val size = content.size
    val id = InputRules.id(requestId).lowercase()
    internal val boundary get() = "Zenbeel-$id"
    internal fun body() = content.multipart(name, folder, boundary)
    internal fun persistenceBytes() = content.copyBytes()
    internal fun writePersistenceBytes(destination: ByteBuffer) { content.writeTo(destination) }
    internal fun matches(item: LibraryItem) = item.kind == "file" && item.name == name &&
        item.parentId?.lowercase() == folder && item.byteSize == size.toLong() && item.trashedAt == null &&
        runCatching { InputRules.id(item.id) }.isSuccess
    companion object {
        internal fun reviewed(name: String, content: UploadContent, folder: String?) = UploadRequest(name, content, folder, UUID.randomUUID().toString())
        internal fun restore(name: String, bytes: ByteArray, folder: String?, id: String) = UploadRequest(name, UploadContent(bytes), folder, id)
    }
}

enum class UploadPhase { IDLE, QUEUED, UPLOADING, FAILED, SAVED, BLOCKED }
data class UploadState(
    val phase: UploadPhase = UploadPhase.IDLE, val name: String = "", val destination: String = "All files",
    val message: String? = null, val receipt: LibraryItem? = null,
    val workspace: String? = null, val durable: Boolean = false, val cleanupPending: Boolean = false,
) {
    val hasPending get() = phase == UploadPhase.QUEUED || phase == UploadPhase.UPLOADING || phase == UploadPhase.FAILED || phase == UploadPhase.BLOCKED || cleanupPending
}

/** One durable request. Recovery never starts a file transmission automatically. */
class UploadSession(private val journal: UploadJournal, private val clientFactory: (String) -> LibraryClient = { LibraryClient(it) }) {
    private data class Pending(val client: LibraryClient, val record: RetainedUpload, var persisted: Boolean)
    private var pending: Pending? = null
    private var loaded = false
    private val mutex = Mutex()
    private val current = MutableStateFlow(UploadState())
    val state = current.asStateFlow()
    val hasPending get() = !loaded || current.value.hasPending

    suspend fun recover(): Boolean {
        if (!mutex.tryLock()) return false
        try { return recoverLocked() } finally { mutex.unlock() }
    }

    private suspend fun recoverLocked(): Boolean {
        if (loaded && current.value.phase != UploadPhase.BLOCKED) return true
        try {
            val record = journal.load()
            pending = record?.let { Pending(clientFactory(it.workspace), it, true) }
            current.value = record?.let { UploadState(UploadPhase.FAILED, it.request.name, it.destination,
                message = "Recovered an upload awaiting confirmation. Choose Retry to check its result.", workspace = it.workspace, durable = true) } ?: UploadState()
            loaded = true
            return true
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) {
            loaded = true
            current.value = UploadState(UploadPhase.BLOCKED,
                message = "Cannot reopen the retained upload. Unlock your device or free storage, then retry recovery. The local copy was kept.")
            return false
        }
    }

    suspend fun submit(client: LibraryClient, request: UploadRequest, destination: String = "All files"): Boolean {
        if (!mutex.tryLock()) return false
        try {
            if (!loaded) recoverLocked()
            if (pending != null || current.value.hasPending) return false
            val record = RetainedUpload(client.workspace, destination, request)
            pending = Pending(client, record, false)
            current.value = UploadState(UploadPhase.UPLOADING, request.name, record.destination, workspace = record.workspace)
            return attempt("upload_start")
        } finally { mutex.unlock() }
    }

    suspend fun retry(action: String = "upload_retry"): Boolean {
        if (!mutex.tryLock()) return false
        try {
            if (pending == null || current.value.phase != UploadPhase.FAILED) return false
            current.value = current.value.copy(phase = UploadPhase.UPLOADING, message = null)
            return attempt(action)
        } finally { mutex.unlock() }
    }

    private suspend fun attempt(action: String): Boolean {
        val upload = requireNotNull(pending)
        try {
            if (!upload.persisted) {
                try {
                    journal.save(upload.record)
                    upload.persisted = true
                    current.value = current.value.copy(durable = true)
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) {
                    current.value = current.value.copy(phase = UploadPhase.FAILED,
                        message = "The local copy could not be saved. No upload was sent. Free storage or unlock your device, then choose Retry.")
                    upload.client.activity("upload_persist_failed")
                    return false
                }
                upload.client.activity("upload_persisted")
            }
            upload.client.activity(action)
            val receipt = upload.client.upload(upload.record.request)
            current.value = current.value.copy(phase = UploadPhase.SAVED, message = null, receipt = receipt, cleanupPending = true)
            clearSavedLocked()
            upload.client.activity("upload_saved")
            return true
        } catch (cancelled: CancellationException) {
            if (current.value.phase != UploadPhase.SAVED) current.value = current.value.copy(
                phase = UploadPhase.FAILED, message = if (upload.persisted) "Upload interrupted. The local copy is saved; choose Retry when ready."
                else "Upload interrupted before local saving finished. Keep the app open and choose Retry.")
            throw cancelled
        } catch (failure: Exception) {
            if (current.value.phase == UploadPhase.SAVED) return true
            current.value = current.value.copy(phase = UploadPhase.FAILED,
                message = failure.message ?: "Upload not confirmed. Check the connection and choose Retry.")
            upload.client.activity("upload_failed")
            return false
        }
    }

    private suspend fun clearSavedLocked(): Boolean {
        val upload = pending ?: return false
        try {
            journal.clear(upload.record.request.id)
            pending = null
            current.value = current.value.copy(cleanupPending = false, durable = false, message = null)
            return true
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) {
            current.value = current.value.copy(message = "Saved on the server. The retained local copy could not be removed; choose Remove local copy.")
            return false
        }
    }

    suspend fun cleanup(): Boolean {
        if (!mutex.tryLock()) return false
        try {
            if (current.value.phase != UploadPhase.SAVED || !current.value.cleanupPending) return false
            val client = pending?.client
            val removed = clearSavedLocked()
            client?.activity("upload_cleanup")
            return removed
        } finally { mutex.unlock() }
    }

    suspend fun discard(): Boolean {
        if (!mutex.tryLock()) return false
        try {
            if (current.value.phase !in setOf(UploadPhase.FAILED, UploadPhase.BLOCKED)) return false
            val client = pending?.client
            try { journal.clear(pending?.record?.request?.id) }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) {
                current.value = current.value.copy(message = "The local copy could not be removed. It was kept; try again after unlocking your device or freeing storage.")
                client?.activity("upload_discard")
                return false
            }
            pending = null; current.value = UploadState(); loaded = true
            client?.activity("upload_discard")
            return true
        } finally { mutex.unlock() }
    }

    fun dismiss(): Boolean {
        if (!mutex.tryLock()) return false
        try {
            if (current.value.phase != UploadPhase.SAVED || current.value.cleanupPending) return false
            current.value = UploadState(); return true
        } finally { mutex.unlock() }
    }
}
