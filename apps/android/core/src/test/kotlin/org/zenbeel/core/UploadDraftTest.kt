// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import org.junit.Assert.*
import org.junit.Test

class UploadDraftTest {
    private val folder = LibraryItem("a1111111-1111-4111-8111-111111111111", "Receipts", "folder")

    @Test fun reviewKeepsOriginalBytesAndFolderChoicesUntilConfirmation() {
        val bytes = byteArrayOf(0, 1, 2, 3, 4)
        val folders = mutableListOf(folder)
        val draft = UploadDraft("Original.bin", bytes, folder.id, folders)
        bytes.fill(99); folders.clear()
        assertEquals("Original.bin", draft.name)
        assertEquals(folder.id, draft.folder)
        assertEquals(listOf(folder), draft.folders)
        assertEquals(5, draft.size)
        val request = draft.request(" Reviewed-家族.pdf ", folder.id.uppercase())
        assertEquals("Reviewed-家族.pdf", request.name)
        assertEquals(folder.id, request.folder)
        assertEquals("Receipts", draft.destination(request.folder))
        assertTrue(request.body().toList().windowed(5).any { it == listOf<Byte>(0, 1, 2, 3, 4) })
        assertFalse(request.body().decodeToString().contains("Original.bin"))
        val root = draft.request("root.bin", null)
        assertNull(root.folder)
        assertEquals("All files", draft.destination(null))
        assertNotEquals(request.id, root.id)
    }

    @Test fun invalidNamesRemainEditableWithoutLosingTheSource() {
        val draft = UploadDraft("bad/name", byteArrayOf(42))
        for (name in listOf("", "../file", "bad\nname", "x".repeat(201))) {
            assertThrows(ClientException::class.java) { draft.request(name, null) }
        }
        val corrected = draft.request("fixed.txt", null)
        assertEquals(1, corrected.size)
        assertTrue(corrected.body().contains(42.toByte()))
    }

    @Test fun destinationsMustBeActiveFoldersFromTheCapturedWorkspace() {
        val file = folder.copy(id = "22222222-2222-4222-8222-222222222222", kind = "file")
        val trashed = folder.copy(id = "33333333-3333-4333-8333-333333333333", trashedAt = "2026-12-14T00:00:00Z")
        val malformed = folder.copy(id = "invalid")
        val draft = UploadDraft("file.txt", byteArrayOf(), folders = listOf(folder, folder, file, trashed, malformed))
        assertEquals(listOf(folder), draft.folders)
        for (id in listOf(file.id, trashed.id, malformed.id, "44444444-4444-4444-8444-444444444444")) {
            assertThrows(ClientException::class.java) { draft.request("file.txt", id) }
            assertThrows(ClientException::class.java) { draft.destination(id) }
        }
        assertThrows(ClientException::class.java) { UploadDraft("file.txt", byteArrayOf(), file.id, listOf(folder)) }
    }

    @Test fun reviewEnforcesTheSameByteLimitAsAnUpload() {
        assertEquals(0, UploadDraft("empty", byteArrayOf()).size)
        assertEquals(InputRules.MAX_BYTES, UploadDraft("limit", ByteArray(InputRules.MAX_BYTES)).size)
        assertThrows(ClientException::class.java) { UploadDraft("large", ByteArray(InputRules.MAX_BYTES + 1)) }
    }
}
