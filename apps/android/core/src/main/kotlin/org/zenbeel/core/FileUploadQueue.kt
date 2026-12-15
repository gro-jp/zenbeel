// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.nio.channels.FileChannel
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.Path
import java.nio.file.StandardOpenOption.*
import java.nio.file.attribute.PosixFilePermissions
import java.util.Locale
import java.util.stream.Collectors
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Metadata only: file bytes are loaded for one transfer at a time. */
data class QueueEntry(
    val key: String, val requestId: String?, val name: String, val destination: String,
    val workspace: String?, val size: Int, val blocked: Boolean,
) {
    internal constructor(key: String, upload: RetainedUpload?) : this(key, upload?.request?.id,
        upload?.request?.name ?: "Upload recovery unavailable", upload?.destination ?: "Unknown destination",
        upload?.workspace, upload?.request?.size ?: 0, upload == null)
    internal constructor(key: String, metadata: UploadMetadata) : this(key, metadata.id, metadata.name,
        metadata.destination, metadata.workspace, metadata.size, false)
}

interface UploadQueueStore {
    suspend fun list(): List<QueueEntry>
    suspend fun load(key: String): RetainedUpload?
    suspend fun save(upload: RetainedUpload): QueueEntry
    suspend fun clear(key: String, requestId: String?)
}

/** Identifies a possibly published record after a failed durability barrier. */
class QueueSaveFailure(val key: String, message: String) : Exception(message)

/** Five independent encrypted records, with no plaintext metadata index.
 * The v0.0.7 record stays in its original location and is always listed first. */
class FileUploadQueue(directory: Path, private val cipher: UploadCipher, private val durability: JournalDurability = FileJournalDurability()) : UploadQueueStore {
    private val directory = directory.toAbsolutePath().normalize()
    private val journals = mutableMapOf<String, UploadJournalFiles>()

    override suspend fun list(): List<QueueEntry> = locked { listLocked() }
    override suspend fun load(key: String): RetainedUpload? = locked {
        journal(key).load()?.also { validate(key, it) }
    }
    override suspend fun save(upload: RetainedUpload): QueueEntry = locked {
        val entries = listLocked()
        require(entries.none { it.blocked }) { "Recover or discard the unreadable copy before adding files." }
        require(entries.all { it.workspace == upload.workspace }) { "Queued files belong to another workspace." }
        val existing = entries.firstOrNull { it.requestId == upload.request.id }
        if (existing != null) {
            try { journal(existing.key).save(upload) }
            catch (failure: Exception) { throw QueueSaveFailure(existing.key, failure.message ?: "The local copy could not be saved.") }
            existing
        } else {
            require(entries.size < MAX_FILES && entries.sumOf { it.size.toLong() } + upload.request.size <= MAX_BYTES) {
                "The queue holds up to 5 files and 50 MiB. Finish or discard a pending transfer before adding this file."
            }
            val maximum = keys().maxOfOrNull { sequence(it)!! } ?: 0
            val key = "queue-" + String.format(Locale.ROOT, "%020d", Math.addExact(maximum, 1L)) + "-" + upload.request.id
            try { journal(key).save(upload) }
            catch (failure: Exception) { throw QueueSaveFailure(key, failure.message ?: "The local copy could not be saved.") }
            QueueEntry(key, upload)
        }
    }
    override suspend fun clear(key: String, requestId: String?) = locked {
        journal(key).clear(requestId)
        if (key != LEGACY) removeEmpty(key)
        durability.syncDirectory(directory)
        durability.syncDirectory(directory.parent)
    }

    private fun listLocked(): List<QueueEntry> {
        val result = mutableListOf<QueueEntry>()
        for (key in listOf(LEGACY) + keys()) {
            try {
                val metadata = journal(key).metadata()
                if (metadata != null) {
                    require(key == LEGACY || key.endsWith("-" + metadata.id)) { "The queue record changed. Its copy was kept." }
                    result += QueueEntry(key, metadata)
                }
                else if (key != LEGACY) removeEmpty(key)
            } catch (_: Exception) { result += QueueEntry(key, null) }
        }
        require(result.size <= MAX_FILES) { "The queue contains too many records. All copies were kept." }
        require(result.mapNotNull { it.workspace }.toSet().size <= 1) { "The queue contains inconsistent workspaces. All copies were kept." }
        val identities = result.mapNotNull { it.requestId }
        require(identities.toSet().size == identities.size && result.sumOf { it.size.toLong() } <= MAX_BYTES) {
            "The queue contains duplicate requests or exceeds 50 MiB. All copies were kept."
        }
        return result
    }
    private fun journal(key: String): UploadJournalFiles {
        require(key == LEGACY || sequence(key) != null) { "Invalid queue record." }
        return journals.getOrPut(key) { UploadJournalFiles(if (key == LEGACY) directory else directory.resolve(key), cipher, durability) }
    }
    private fun validate(key: String, upload: RetainedUpload) {
        require(key == LEGACY || key.endsWith("-" + upload.request.id)) { "The queue record changed. Its copy was kept." }
    }
    private fun keys(): List<String> = Files.list(directory).use { children ->
        val result = children.map { it.fileName.toString() }.filter { it.startsWith("queue-") }.limit((MAX_FILES + 1).toLong()).collect(Collectors.toList())
        require(result.size <= MAX_FILES && result.all { sequence(it) != null }) { "Unsupported queue records were kept." }
        result.sorted()
    }
    private fun removeEmpty(key: String) {
        val child = directory.resolve(key)
        val names = Files.list(child).use { children -> children.map { it.fileName.toString() }.limit(2).collect(Collectors.toList()) }
        require(names.all { it == ".lock" }) { "Unexpected queue data was kept." }
        Files.deleteIfExists(child.resolve(".lock"))
        Files.delete(child)
        journals.remove(key)
        durability.syncDirectory(directory)
    }
    private suspend fun <T> locked(operation: () -> T): T = withContext(Dispatchers.IO) {
        locks.computeIfAbsent(directory.toString()) { ReentrantLock() }.withLock {
            Files.createDirectories(directory, PRIVATE_DIRECTORY)
            require(Files.isDirectory(directory, NOFOLLOW_LINKS)) { "Invalid queue directory." }
            val lock = directory.resolve(".queue.lock")
            if (Files.exists(lock, NOFOLLOW_LINKS)) require(Files.isRegularFile(lock, NOFOLLOW_LINKS))
            FileChannel.open(lock, setOf(CREATE, WRITE, NOFOLLOW_LINKS), PRIVATE_FILE).use { channel ->
                channel.lock().use { operation() }
            }
        }
    }
    companion object {
        const val MAX_FILES = 5
        const val MAX_BYTES = 50L * 1024 * 1024
        private const val LEGACY = "legacy"
        private val NAME = Regex("queue-([0-9]{20})-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
        private fun sequence(key: String): Long? = NAME.matchEntire(key)?.groupValues?.get(1)?.toLongOrNull()
        private val locks = ConcurrentHashMap<String, ReentrantLock>()
        private val PRIVATE_FILE = PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------"))
        private val PRIVATE_DIRECTORY = PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rwx------"))
    }
}
