// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.io.ByteArrayOutputStream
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
class FileUploadJournal(directory: Path, private val cipher: UploadCipher, private val durability: JournalDurability = FileJournalDurability()) : UploadJournal {
    private val directory = directory.toAbsolutePath().normalize()
    private val record = this.directory.resolve("pending.enc")
    private var observedDigest: ByteArray? = null

    override suspend fun load(): RetainedUpload? = locked {
        observedDigest = null
        val encrypted = readRecord()
        if (encrypted == null) { syncDirectories(); null }
        else {
            observedDigest = digest(encrypted)
            val upload = RetainedUpload.decode(cipher.open(encrypted))
            // Finish publication if the previous process died before syncing the directory.
            durability.syncFile(record)
            syncDirectories()
            upload
        }
    }

    override suspend fun save(upload: RetainedUpload) = locked {
        val plaintext = upload.encode()
        val existing = readRecord()
        if (existing != null) {
            require(RetainedUpload.decode(cipher.open(existing)).encode().contentEquals(plaintext)) { "Another upload occupies the journal" }
            durability.syncFile(record)
            syncDirectories()
        } else {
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
            } finally { runCatching { Files.deleteIfExists(temporary) } }
        }
    }

    override suspend fun clear(requestId: String?) = locked {
        val existing = readRecord()
        if (existing != null) {
            if (requestId != null) require(RetainedUpload.decode(cipher.open(existing)).request.id == requestId) { "Another upload occupies the journal" }
            else require(observedDigest?.contentEquals(digest(existing)) == true) { "The retained copy changed; recover it before discarding" }
            Files.delete(record)
        }
        syncDirectories()
        observedDigest = null
    }

    private fun digest(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)
    private fun readRecord(): ByteArray? {
        if (!Files.exists(record, NOFOLLOW_LINKS)) {
            // exists() also returns false on access errors; opening distinguishes them from absence.
            try { FileChannel.open(record, READ, NOFOLLOW_LINKS).close() }
            catch (_: NoSuchFileException) { return null }
        }
        require(Files.isRegularFile(record, NOFOLLOW_LINKS)) { "The retained copy is not a regular file" }
        return FileChannel.open(record, READ, NOFOLLOW_LINKS).use { channel ->
            require(channel.size() in 0..RetainedUpload.MAX_ENCRYPTED_BYTES.toLong())
            val output = ByteArrayOutputStream()
            val buffer = ByteBuffer.allocate(65536)
            while (true) {
                buffer.clear()
                val count = channel.read(buffer)
                if (count < 0) break
                require(output.size() + count <= RetainedUpload.MAX_ENCRYPTED_BYTES)
                output.write(buffer.array(), 0, count)
            }
            output.toByteArray()
        }
    }
    private fun syncDirectories() {
        durability.syncDirectory(directory)
        durability.syncDirectory(directory.parent)
    }

    private suspend fun <T> locked(operation: () -> T): T = withContext(Dispatchers.IO) {
        // FileChannel's lock rejects overlapping locks in one JVM instead of waiting.
        locks.computeIfAbsent(directory.toString()) { ReentrantLock() }.withLock {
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
