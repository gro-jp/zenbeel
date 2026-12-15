// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withContext

data class TransferItem(val entry: QueueEntry, val state: UploadState) { val id get() = entry.key }

private class SelectedUploadJournal(private val store: UploadQueueStore, private val entry: QueueEntry) : UploadJournal {
    override suspend fun load(): RetainedUpload? {
        val record = store.load(entry.key)
        require(record != null && record.request.id == entry.requestId && record.workspace == entry.workspace) {
            "The retained upload changed. Recover the queue before retrying."
        }
        return record
    }
    override suspend fun save(upload: RetainedUpload) { store.save(upload) }
    override suspend fun clear(requestId: String?) { store.clear(entry.key, requestId) }
}

/** Metadata stays in memory; only one attempted request contains file bytes.
 * Save starts immediately for an empty queue. Existing work needs explicit Resume. */
class TransferSession(private val store: UploadQueueStore, private val clientFactory: (String) -> LibraryClient = { LibraryClient(it) }) {
    private data class Unsaved(val record: RetainedUpload, val client: LibraryClient, var key: String)
    private val clients = mutableMapOf<String, LibraryClient>()
    private var unsaved: Unsaved? = null
    private var loaded = false
    private var recoveryBlocked = false
    private var selected: String? = null
    private val mutex = Mutex()
    private val active = MutableStateFlow(false)
    private val currentItems = MutableStateFlow<List<TransferItem>>(emptyList())
    private val current = MutableStateFlow(UploadState())
    val operating = active.asStateFlow()
    val items = currentItems.asStateFlow()
    val state = current.asStateFlow()
    var rejection: String? = null
        private set
    val hasPending get() = !loaded || recoveryBlocked || currentItems.value.any { it.state.hasPending }
    val pendingCount get() = currentItems.value.count { it.state.hasPending }
    val pendingBytes get() = currentItems.value.filter { it.state.hasPending }.sumOf { it.entry.size.toLong() }
    val canAdd get() = !active.value && loaded && !recoveryBlocked && unsaved == null &&
        currentItems.value.none { it.state.phase == UploadPhase.BLOCKED || it.state.cleanupPending } &&
        pendingCount < FileUploadQueue.MAX_FILES && pendingBytes < FileUploadQueue.MAX_BYTES

    fun validation(size: Int, workspace: String): String? {
        if (!loaded || recoveryBlocked || unsaved != null || currentItems.value.any { it.state.phase == UploadPhase.BLOCKED || it.state.cleanupPending }) {
            return "Recover or clean up the retained copy before adding files."
        }
        val pending = currentItems.value.filter { it.state.hasPending }
        if (pending.any { it.entry.workspace != workspace }) return "Queued files belong to another workspace."
        if (pending.size >= FileUploadQueue.MAX_FILES || pendingBytes + size > FileUploadQueue.MAX_BYTES) {
            return "The queue holds up to 5 files and 50 MiB. Finish or discard a pending transfer before adding this file."
        }
        return null
    }
    suspend fun recover(): Boolean = guarded {
        if (unsaved != null) return@guarded false
        recoverLocked()
    }
    private suspend fun recoverLocked(): Boolean {
        try {
            val entries = store.list()
            val previous = currentItems.value.associateBy { it.id }
            val completed = currentItems.value.filter { !it.state.hasPending }
            currentItems.value = entries.map { entry ->
                val old = previous[entry.key]
                if (old != null && old.state.phase == UploadPhase.SAVED && old.entry.requestId == entry.requestId) old
                else TransferItem(entry, makeState(entry, if (entry.blocked) UploadPhase.BLOCKED else UploadPhase.FAILED,
                    message = if (entry.blocked) "Cannot reopen this copy. Unlock the device or correct storage access, then retry recovery."
                    else "Recovered an upload awaiting confirmation. Choose Retry or Resume transfers.", durable = !entry.blocked))
            } + completed.takeLast(5).filter { old -> entries.none { it.key == old.id } }
            loaded = true; recoveryBlocked = false
            select(currentItems.value.firstOrNull()?.id)
            return entries.none { it.blocked }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) {
            loaded = true; recoveryBlocked = true; selected = null
            current.value = UploadState(UploadPhase.BLOCKED, message = "The queue could not be inspected. All copies were kept. Correct storage access and retry recovery.")
            return false
        }
    }

    suspend fun submit(client: LibraryClient, request: UploadRequest, destination: String = "All files"): Boolean = guarded {
        if (!loaded) recoverLocked()
        rejection = validation(request.size, client.workspace)
        if (rejection != null) return@guarded false
        val hadPending = hasPending
        val record = RetainedUpload(client.workspace, destination, request)
        clients[record.workspace] = client
        val key = "memory-" + request.id
        unsaved = Unsaved(record, client, key)
        val memory = QueueEntry(key, record)
        put(memory, makeState(memory, UploadPhase.UPLOADING))
        val entry = persistLocked() ?: return@guarded false
        if (hadPending) { client.activity("transfer_queued"); true }
        else attemptLocked(entry.key, "upload_start")
    }
    private suspend fun persistLocked(): QueueEntry? {
        val pending = unsaved ?: return null
        try {
            // Complete the publication handshake even if the screen's coroutine is cancelled.
            val entry = withContext(NonCancellable) { store.save(pending.record) }
            currentItems.value = currentItems.value.filter { it.id != pending.key }
            unsaved = null
            put(entry, makeState(entry, UploadPhase.QUEUED, "Saved on this device. Choose Resume transfers when ready.", durable = true))
            pending.client.activity("upload_persisted")
            return entry
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) {
            val key = (failure as? QueueSaveFailure)?.key ?: pending.key
            currentItems.value = currentItems.value.filter { it.id != pending.key }
            unsaved?.key = key
            val entry = QueueEntry(key, pending.record)
            put(entry, makeState(entry, UploadPhase.FAILED,
                "The local copy could not be saved. No upload was sent. Keep the app open, correct storage access and choose Retry."))
            pending.client.activity("upload_persist_failed")
            return null
        }
    }
    suspend fun retry(key: String? = null): Boolean = guarded {
        val target = key ?: selected ?: return@guarded false
        val row = item(target) ?: return@guarded false
        if (row.state.phase !in setOf(UploadPhase.QUEUED, UploadPhase.FAILED)) return@guarded false
        retryLocked(target)
    }
    private suspend fun retryLocked(key: String): Boolean {
        val target = if (unsaved?.key == key) persistLocked()?.key ?: return false else key
        return attemptLocked(target, "upload_retry")
    }
    suspend fun resume(): Boolean = guarded {
        if (recoveryBlocked || !loaded) return@guarded false
        val pending = currentItems.value.filter { it.state.hasPending }
        if (pending.isEmpty()) return@guarded false
        runCatching { client(pending.first().entry) }.getOrNull()?.activity("transfer_resume")
        for (row in pending) {
            if (row.state.phase !in setOf(UploadPhase.QUEUED, UploadPhase.FAILED)) { select(row.id); return@guarded false }
            if (!retryLocked(row.id) || currentItems.value.any { it.state.cleanupPending }) return@guarded false
        }
        true
    }
    private suspend fun attemptLocked(key: String, action: String): Boolean {
        val row = item(key) ?: return false
        if (row.state.phase !in setOf(UploadPhase.QUEUED, UploadPhase.FAILED)) return false
        try {
            val api = client(row.entry)
            val driver = UploadSession(SelectedUploadJournal(store, row.entry)) { api }
            if (!driver.recover()) {
                put(row.entry, makeState(row.entry, UploadPhase.BLOCKED, "This copy could not be reopened. Retry recovery before sending it."))
                api.activity("upload_recovery_failed")
                return false
            }
            put(row.entry, makeState(row.entry, UploadPhase.UPLOADING, durable = true))
            try { return driver.retry(action) }
            finally { put(row.entry, driver.state.value) }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) {
            put(row.entry, makeState(row.entry, UploadPhase.BLOCKED, failure.message))
            return false
        }
    }

    suspend fun cleanup(key: String? = null): Boolean = guarded {
        val target = key ?: selected ?: return@guarded false
        val row = item(target) ?: return@guarded false
        if (row.state.phase != UploadPhase.SAVED || !row.state.cleanupPending) return@guarded false
        var removed = false
        try {
            withContext(NonCancellable) { store.clear(target, row.entry.requestId) }
            put(row.entry, row.state.copy(durable = false, cleanupPending = false, message = null))
            removed = true
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { put(row.entry, row.state) }
        runCatching { client(row.entry) }.getOrNull()?.activity("upload_cleanup")
        removed
    }
    suspend fun discard(key: String? = null): Boolean = guarded {
        val target = key ?: selected ?: return@guarded false
        val row = item(target) ?: return@guarded false
        if (row.state.phase !in setOf(UploadPhase.FAILED, UploadPhase.QUEUED, UploadPhase.BLOCKED)) return@guarded false
        var removed = false
        try {
            if (!target.startsWith("memory-")) withContext(NonCancellable) {
                store.clear(target, if (row.state.phase == UploadPhase.BLOCKED) null else row.entry.requestId)
            }
            if (unsaved?.key == target) unsaved = null
            currentItems.value = currentItems.value.filter { it.id != target }; selectPending()
            removed = true
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) {
            put(row.entry, row.state.copy(message = "The local copy could not be removed. It was kept; correct storage access and try again."))
        }
        runCatching { client(row.entry) }.getOrNull()?.activity("upload_discard")
        removed
    }
    fun dismiss(key: String? = null): Boolean {
        if (!mutex.tryLock()) return false
        try {
            val target = key ?: selected ?: return false
            val row = item(target) ?: return false
            if (row.state.phase != UploadPhase.SAVED || row.state.cleanupPending) return false
            currentItems.value = currentItems.value.filter { it.id != target }; selectPending()
            return true
        } finally { mutex.unlock() }
    }
    fun select(key: String?) { selected = key; current.value = key?.let(::item)?.state ?: UploadState() }
    private fun selectPending() { select(currentItems.value.firstOrNull { it.state.hasPending }?.id ?: currentItems.value.lastOrNull()?.id) }
    private fun item(key: String) = currentItems.value.firstOrNull { it.id == key }
    private fun put(entry: QueueEntry, state: UploadState) {
        val row = TransferItem(entry, state)
        val index = currentItems.value.indexOfFirst { it.id == entry.key }
        currentItems.value = if (index >= 0) currentItems.value.toMutableList().also { it[index] = row }
        else {
            val old = currentItems.value.filter { !it.state.hasPending }.dropLast(4).map { it.id }.toSet()
            currentItems.value.filter { it.id !in old } + row
        }
        select(entry.key)
    }
    private fun client(entry: QueueEntry): LibraryClient {
        val workspace = requireNotNull(entry.workspace) { "The retained workspace is unavailable." }
        return clients.getOrPut(workspace) { clientFactory(workspace) }
    }
    private fun makeState(entry: QueueEntry, phase: UploadPhase, message: String? = null, durable: Boolean = false) =
        UploadState(phase, entry.name, entry.destination, message = message, workspace = entry.workspace, durable = durable)
    private suspend fun guarded(action: suspend () -> Boolean): Boolean {
        if (!mutex.tryLock()) return false
        active.value = true
        try { return action() } finally { active.value = false; mutex.unlock() }
    }
}
