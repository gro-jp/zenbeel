// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.nio.ByteBuffer
import java.nio.channels.FileChannel
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.NoSuchFileException
import java.nio.file.Path
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardOpenOption.*
import java.nio.file.attribute.PosixFilePermissions
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

interface JournalDurability {
    fun syncFile(path: Path)
    fun syncDirectory(path: Path)
}
class FileJournalDurability : JournalDurability {
    override fun syncFile(path: Path) { FileChannel.open(path, WRITE, NOFOLLOW_LINKS).use { it.force(true) } }
    override fun syncDirectory(path: Path) { FileChannel.open(path, READ, NOFOLLOW_LINKS).use { it.force(true) } }
}

/** One encrypted record in app-private, backup-excluded storage. */
class FileUploadJournal(directory: Path, cipher: UploadCipher, durability: JournalDurability = FileJournalDurability()) : UploadJournal {
    private val files = UploadJournalFiles(directory, cipher, durability)
    override suspend fun load() = withContext(Dispatchers.IO) { files.load() }
    override suspend fun save(upload: RetainedUpload) = withContext(Dispatchers.IO) { files.save(upload) }
    override suspend fun clear(requestId: String?) = withContext(Dispatchers.IO) { files.clear(requestId) }
}

internal data class UploadMetadata(val id: String, val name: String, val destination: String, val workspace: String, val size: Int) {
    constructor(upload: RetainedUpload) : this(upload.request.id, upload.request.name, upload.destination, upload.workspace, upload.request.size)
}

/** Synchronous operations allow a queue to hold its lock across several journals. */
internal class UploadJournalFiles(directory: Path, private val cipher: UploadCipher, private val durability: JournalDurability) {
    private val directory = directory.toAbsolutePath().normalize()
    private val record = this.directory.resolve("pending.enc")
    private var observedDigest: ByteArray? = null
    private data class Authenticated(val id: String, val ciphertext: ByteArray, val plaintext: ByteArray,
        val metadata: UploadMetadata, val keyAccess: (() -> Unit)?)
    private var authenticated: Authenticated? = null

    fun metadata(): UploadMetadata? = locked {
        val cached = authenticated
        if (cached != null && cached.keyAccess != null && recordDigest()?.contentEquals(cached.ciphertext) == true) {
            observedDigest = cached.ciphertext
            cached.keyAccess.invoke()
            durability.syncFile(record); syncDirectories()
            cached.metadata
        } else loadLocked()?.let(::UploadMetadata)
    }

    fun load(): RetainedUpload? = locked { loadLocked() }
    private fun loadLocked(): RetainedUpload? {
        observedDigest = null
        authenticated = null
        val encrypted = readRecord()
        return if (encrypted == null) { syncDirectories(); null }
        else {
            observedDigest = digest(encrypted)
            val plaintext = cipher.open(encrypted)
            val upload = RetainedUpload.decode(plaintext)
            // Finish publication if the previous process died before syncing the directory.
            durability.syncFile(record)
            syncDirectories()
            authenticated = Authenticated(upload.request.id, digest(encrypted), digest(plaintext), UploadMetadata(upload), cipher.keyAccessCheck(encrypted))
            upload
        }
    }

    fun save(upload: RetainedUpload) = locked {
        val existing = readRecord()
        if (existing != null) {
            val expected = digest(upload.encode())
            val encryptedDigest = digest(existing)
            val cached = authenticated
            val same = cached != null && cached.id == upload.request.id &&
                cached.ciphertext.contentEquals(encryptedDigest) && cached.plaintext.contentEquals(expected)
            if (!same) require(digest(cipher.open(existing)).contentEquals(expected)) { "Another upload occupies the journal" }
            durability.syncFile(record)
            syncDirectories()
            authenticated = Authenticated(upload.request.id, encryptedDigest, expected, UploadMetadata(upload), cipher.keyAccessCheck(existing))
        } else {
            val plaintext = upload.encode()
            val encrypted = cipher.seal(plaintext)
            require(encrypted.size <= RetainedUpload.MAX_ENCRYPTED_BYTES)
            val temporary = directory.resolve(".pending-${UUID.randomUUID()}.tmp")
            try {
                FileChannel.open(temporary, setOf(CREATE_NEW, WRITE, NOFOLLOW_LINKS), PRIVATE_FILE).use { channel ->
                    val buffer = ByteBuffer.wrap(encrypted)
                    while (buffer.hasRemaining()) channel.write(buffer)
                    durability.syncFile(temporary)
                }
                // No copy/delete fallback: a partially published record must never look complete.
                Files.move(temporary, record, ATOMIC_MOVE)
                syncDirectories()
                authenticated = Authenticated(upload.request.id, digest(encrypted), digest(plaintext), UploadMetadata(upload), cipher.keyAccessCheck(encrypted))
            } finally { runCatching { Files.deleteIfExists(temporary) } }
        }
    }

    fun clear(requestId: String?) = locked {
        val existing = readRecord()
        if (existing != null) {
            if (requestId != null) {
                val cached = authenticated
                // A previously authenticated, unchanged ciphertext needs no
                // second full-size decryption merely to remove the local copy.
                if (cached != null) require(cached.id == requestId && cached.ciphertext.contentEquals(digest(existing))) { "The retained copy changed" }
                else require(RetainedUpload.decode(cipher.open(existing)).request.id == requestId) { "Another upload occupies the journal" }
            }
            else require(observedDigest?.contentEquals(digest(existing)) == true) { "The retained copy changed; recover it before discarding" }
            Files.delete(record)
        }
        syncDirectories()
        observedDigest = null
        authenticated = null
    }

    private fun digest(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)
    private fun recordDigest(): ByteArray? {
        val channel = try { FileChannel.open(record, READ, NOFOLLOW_LINKS) }
        catch (_: NoSuchFileException) { return null }
        return channel.use {
            require(Files.isRegularFile(record, NOFOLLOW_LINKS))
            val length = channel.size()
            require(length in 0..RetainedUpload.MAX_ENCRYPTED_BYTES.toLong())
            val hasher = MessageDigest.getInstance("SHA-256")
            val buffer = ByteBuffer.allocate(8192)
            var total = 0L
            while (true) {
                buffer.clear()
                val count = channel.read(buffer)
                if (count < 0) break
                total += count
                require(total <= length) { "The retained copy grew during reading" }
                buffer.flip(); hasher.update(buffer)
            }
            require(total == length) { "The retained copy was truncated" }
            hasher.digest()
        }
    }
    private fun readRecord(): ByteArray? {
        if (!Files.exists(record, NOFOLLOW_LINKS)) {
            // exists() also returns false on access errors; opening distinguishes them from absence.
            try { FileChannel.open(record, READ, NOFOLLOW_LINKS).close() }
            catch (_: NoSuchFileException) { return null }
        }
        require(Files.isRegularFile(record, NOFOLLOW_LINKS)) { "The retained copy is not a regular file" }
        return FileChannel.open(record, READ, NOFOLLOW_LINKS).use { channel ->
            val length = channel.size()
            require(length in 0..RetainedUpload.MAX_ENCRYPTED_BYTES.toLong())
            val bytes = ByteArray(length.toInt())
            val buffer = ByteBuffer.wrap(bytes)
            while (buffer.hasRemaining()) require(channel.read(buffer) >= 0) { "The retained copy was truncated" }
            require(channel.read(ByteBuffer.allocate(1)) == -1) { "The retained copy grew during reading" }
            bytes
        }
    }
    private fun syncDirectories() {
        durability.syncDirectory(directory)
        durability.syncDirectory(directory.parent)
    }

    private fun <T> locked(operation: () -> T): T {
        // FileChannel's lock rejects overlapping locks in one JVM instead of waiting.
        return locks.computeIfAbsent(directory.toString()) { ReentrantLock() }.withLock {
            Files.createDirectories(directory, PRIVATE_DIRECTORY)
            require(Files.isDirectory(directory, NOFOLLOW_LINKS))
            val lock = directory.resolve(".lock")
            if (Files.exists(lock, NOFOLLOW_LINKS)) require(Files.isRegularFile(lock, NOFOLLOW_LINKS))
            FileChannel.open(lock, setOf(CREATE, WRITE, NOFOLLOW_LINKS), PRIVATE_FILE).use { channel ->
                channel.lock().use {
                    Files.list(directory).use { paths ->
                        paths.filter { it.fileName.toString().matches(TEMPORARY) }.forEach { Files.delete(it) }
                    }
                    operation()
                }
            }
        }
    }
    companion object {
        private val locks = ConcurrentHashMap<String, ReentrantLock>()
        private val PRIVATE_FILE = PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------"))
        private val PRIVATE_DIRECTORY = PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rwx------"))
        private val TEMPORARY = Regex("\\.pending-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\\.tmp")
    }
}
