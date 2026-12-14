// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.attribute.PosixFilePermissions
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

private class TestMaster(private val key: ByteArray = ByteArray(32) { 42 }) : UploadKeyProtector {
    override fun wrap(key: ByteArray, associatedData: ByteArray): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(this.key, "AES"))
        cipher.updateAAD(associatedData)
        return cipher.iv + cipher.doFinal(key)
    }
    override fun unwrap(wrapped: ByteArray, associatedData: ByteArray): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, wrapped.copyOfRange(0, 12)))
        cipher.updateAAD(associatedData)
        return cipher.doFinal(wrapped.copyOfRange(12, wrapped.size))
    }
}
private class FailingDurability : JournalDurability {
    var failFile = false
    var failDirectory = false
    val real = FileJournalDurability()
    override fun syncFile(path: Path) { if (failFile) throw IOException("file sync failed"); real.syncFile(path) }
    override fun syncDirectory(path: Path) { if (failDirectory) throw IOException("directory sync failed"); real.syncDirectory(path) }
}

class FileUploadJournalTest {
    @get:Rule val temporary = TemporaryFolder()
    private fun root() = temporary.newFolder().toPath().resolve("pending-upload-v1")
    private fun cipher(key: ByteArray = ByteArray(32) { 42 }) = EnvelopeUploadCipher(TestMaster(key))
    private fun upload(bytes: ByteArray = "private document contents 家族".toByteArray()) = RetainedUpload(
        "http://127.0.0.1:7140", "Private folder", UploadRequest("secret-家族.txt", bytes))

    @Test fun actualEnvelopeEncryptionIsRandomizedAndAuthenticatesEveryPart() {
        val plain = upload().encode()
        val first = cipher().seal(plain)
        val second = cipher().seal(plain)
        assertFalse(first.contentEquals(second))
        assertArrayEquals(plain, cipher().open(first))
        assertFalse(first.toString(Charsets.ISO_8859_1).contains("secret-"))
        for (index in listOf(0, first.size / 2, first.lastIndex)) {
            val damaged = first.copyOf().also { it[index] = (it[index].toInt() xor 1).toByte() }
            assertThrows(Exception::class.java) { cipher().open(damaged) }
        }
        assertThrows(Exception::class.java) { cipher(ByteArray(32) { 7 }).open(first) }
        assertThrows(Exception::class.java) { cipher().open(first.copyOf(first.size - 1)) }
        assertThrows(Exception::class.java) { cipher().open(byteArrayOf()) }
    }

    @Test fun everyEnvelopeWrapsAFreshRawDataKeyWithAnAuthenticatedPurpose() {
        val master = TestMaster()
        val keys = mutableListOf<ByteArray>()
        val contexts = mutableListOf<ByteArray>()
        val protector = object : UploadKeyProtector {
            override fun wrap(key: ByteArray, associatedData: ByteArray): ByteArray {
                keys += key.copyOf(); contexts += associatedData.copyOf()
                return master.wrap(key, associatedData)
            }
            override fun unwrap(wrapped: ByteArray, associatedData: ByteArray) = master.unwrap(wrapped, associatedData)
        }
        val cipher = EnvelopeUploadCipher(protector)
        val plaintext = upload().encode()
        val first = cipher.seal(plaintext); val second = cipher.seal(plaintext)
        assertEquals(2, keys.size)
        assertTrue(keys.all { it.size == 32 })
        assertFalse(keys[0].contentEquals(keys[1]))
        assertTrue(contexts.all { it.isNotEmpty() })
        assertArrayEquals(plaintext, cipher.open(first))
        assertArrayEquals(plaintext, cipher.open(second))
    }

    @Test fun diskRecordIsPrivateEncryptedAndReopensWithExactlyTheSameRequest() = runBlocking {
        val root = root(); val source = upload()
        val journal = FileUploadJournal(root, cipher())
        assertNull(journal.load())
        journal.save(source)
        val path = root.resolve("pending.enc"); val encrypted = Files.readAllBytes(path)
        assertFalse(encrypted.toString(Charsets.ISO_8859_1).contains("private document"))
        assertEquals(PosixFilePermissions.fromString("rw-------"), Files.getPosixFilePermissions(path))
        assertEquals(PosixFilePermissions.fromString("rwx------"), Files.getPosixFilePermissions(root))
        assertArrayEquals(source.encode(), FileUploadJournal(root, cipher()).load()!!.encode())
        journal.save(source)
        assertArrayEquals(encrypted, Files.readAllBytes(path))
        assertThrows(Exception::class.java) { runBlocking { journal.save(upload()) } }
        assertArrayEquals(encrypted, Files.readAllBytes(path))
        assertThrows(Exception::class.java) { runBlocking { journal.clear("11111111-1111-4111-8111-111111111111") } }
        journal.clear(source.request.id)
        journal.clear(source.request.id)
        assertNull(FileUploadJournal(root, cipher()).load())
    }

    @Test fun corruptOrLockedRecordsAreKeptAndExplicitDiscardCannotRemoveAReplacement() = runBlocking {
        val root = root(); val source = upload()
        FileUploadJournal(root, cipher()).save(source)
        val path = root.resolve("pending.enc"); val valid = Files.readAllBytes(path)
        val locked = FileUploadJournal(root, cipher(ByteArray(32) { 7 }))
        assertThrows(Exception::class.java) { runBlocking { locked.load() } }
        assertArrayEquals(valid, Files.readAllBytes(path))
        val broken = valid.copyOf().also { it[it.lastIndex] = (it.last().toInt() xor 1).toByte() }
        Files.write(path, broken)
        val journal = FileUploadJournal(root, cipher())
        assertThrows(Exception::class.java) { runBlocking { journal.load() } }
        assertThrows(Exception::class.java) { runBlocking { journal.save(upload()) } }
        assertArrayEquals(broken, Files.readAllBytes(path))
        Files.write(path, valid)
        assertThrows(Exception::class.java) { runBlocking { journal.clear(null) } }
        assertArrayEquals(valid, Files.readAllBytes(path))
        Files.write(path, broken)
        journal.clear(null)
        assertNull(journal.load())
    }

    @Test fun failedDurabilityBarriersAreReportedAndPublishedBytesRemainRecoverable() = runBlocking {
        val root = root(); val source = upload(); val sync = FailingDurability()
        val journal = FileUploadJournal(root, cipher(), sync)
        sync.failFile = true
        assertThrows(Exception::class.java) { runBlocking { journal.save(source) } }
        assertFalse(Files.exists(root.resolve("pending.enc")))
        sync.failFile = false; sync.failDirectory = true
        assertThrows(Exception::class.java) { runBlocking { journal.save(source) } }
        assertTrue(Files.exists(root.resolve("pending.enc")))
        assertThrows(Exception::class.java) { runBlocking { journal.load() } }
        assertArrayEquals(source.encode(), FileUploadJournal(root, cipher()).load()!!.encode())
        sync.failDirectory = false; journal.save(source)
        sync.failDirectory = true
        assertThrows(Exception::class.java) { runBlocking { journal.clear(source.request.id) } }
        sync.failDirectory = false; journal.clear(source.request.id)
        assertNull(journal.load())
        Files.list(root).use { paths -> assertTrue(paths.noneMatch { it.fileName.toString().endsWith(".tmp") }) }
    }

    @Test fun cleanupCannotRemoveAChangedRecordEvenWhenItsIdentityWasReused() = runBlocking {
        val root = root(); val source = upload(); val journal = FileUploadJournal(root, cipher())
        journal.save(source)
        assertEquals(source.request.id, journal.load()!!.request.id)
        val changed = RetainedUpload(source.workspace, source.destination,
            UploadRequest.restore(source.request.name, "different content".toByteArray(), source.request.folder, source.request.id))
        val replacement = cipher().seal(changed.encode())
        Files.write(root.resolve("pending.enc"), replacement)
        assertThrows(Exception::class.java) { runBlocking { journal.clear(source.request.id) } }
        assertArrayEquals(replacement, Files.readAllBytes(root.resolve("pending.enc")))
        assertArrayEquals(changed.encode(), journal.load()!!.encode())
        journal.clear(changed.request.id)
        assertNull(journal.load())
    }

    @Test fun concurrentWritersNeverReplaceEachOther() = runBlocking {
        val root = root(); val first = upload(); val second = upload()
        val results = coroutineScope {
            listOf(first, second).map { record -> async { runCatching { FileUploadJournal(root, cipher()).save(record) } } }.map { it.await() }
        }
        assertEquals(1, results.count { it.isSuccess })
        val recovered = FileUploadJournal(root, cipher()).load()!!
        assertEquals(listOf(first, second)[results.indexOfFirst { it.isSuccess }].request.id, recovered.request.id)
    }

    @Test fun symlinksAndOversizedRecordsAreRejectedWithoutTouchingTheirTargets() = runBlocking {
        val root = root(); val journal = FileUploadJournal(root, cipher()); journal.load()
        val other = temporary.newFile().toPath(); Files.write(other, "leave me".toByteArray())
        Files.createSymbolicLink(root.resolve("pending.enc"), other)
        assertThrows(Exception::class.java) { runBlocking { journal.load() } }
        assertThrows(Exception::class.java) { runBlocking { journal.clear(null) } }
        assertThrows(Exception::class.java) { runBlocking { journal.save(upload()) } }
        assertEquals("leave me", Files.readString(other))
        Files.delete(root.resolve("pending.enc"))
        java.io.RandomAccessFile(root.resolve("pending.enc").toFile(), "rw").use { it.setLength(RetainedUpload.MAX_ENCRYPTED_BYTES.toLong() + 1) }
        assertThrows(Exception::class.java) { runBlocking { journal.load() } }
        assertTrue(Files.exists(root.resolve("pending.enc")))
    }

    @Test fun maximumSizedPayloadRemainsWithinTheEncryptedBound() = runBlocking {
        val root = root(); val source = upload(ByteArray(InputRules.MAX_BYTES) { (it % 251).toByte() })
        FileUploadJournal(root, cipher()).save(source)
        assertTrue(Files.size(root.resolve("pending.enc")) <= RetainedUpload.MAX_ENCRYPTED_BYTES)
        assertArrayEquals(source.request.persistenceBytes(), FileUploadJournal(root, cipher()).load()!!.request.persistenceBytes())
    }
}
