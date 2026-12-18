// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import org.junit.Assert.*
import org.junit.Test

class UploadContentTest {
    @Test fun reviewedRequestsShareAnImmutableOriginalButKeepIndependentIdentities() {
        val source = byteArrayOf(0, -1, 13, 10, 42)
        val original = source.copyOf()
        val content = UploadContent(source)
        source.fill(99)
        val first = UploadRequest.reviewed("first.bin", content, null)
        val second = UploadRequest.reviewed("second.bin", content, null)
        first.persistenceBytes().fill(55)
        assertEquals(original.size, content.size)
        assertArrayEquals(original, first.persistenceBytes())
        assertArrayEquals(original, second.persistenceBytes())
        assertNotEquals(first.id, second.id)
        assertEquals("first.bin", first.name)
        assertEquals("second.bin", second.name)
        val saved = RetainedUpload("http://localhost:7140", "All files", first)
        assertArrayEquals(original, RetainedUpload.decode(saved.encode()).request.persistenceBytes())
    }

    @Test fun immutableContentEnforcesTheOriginalByteLimit() {
        assertEquals(0, UploadContent(byteArrayOf()).size)
        assertEquals(InputRules.MAX_BYTES, UploadContent(ByteArray(InputRules.MAX_BYTES)).size)
        assertThrows(ClientException::class.java) { UploadContent(ByteArray(InputRules.MAX_BYTES + 1)) }
    }
}
