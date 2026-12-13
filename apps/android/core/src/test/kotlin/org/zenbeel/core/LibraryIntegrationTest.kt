// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

class LibraryIntegrationTest {
    @Test fun fileLifecycle() = runBlocking {
        val address = requireNotNull(System.getenv("ZENBEEL_MOBILE_URL")) { "Integration server is required" }
        val client = LibraryClient(address)
        val prefix = "Kotlin-${UUID.randomUUID()}"
        client.createFolder(prefix)
        val folder = client.library().folders.first { it.name == prefix }
        val bytes = byteArrayOf(0, -1, 13, 10, 99)
        client.upload("$prefix.bin", bytes)
        val file = client.library(search = "$prefix.bin").items.first { it.kind == "file" }
        assertArrayEquals(bytes, client.download(file.id))
        client.rename(file.id, "$prefix-renamed.bin")
        client.move(file.id, folder.id)
        assertTrue(client.library(folder = folder.id).items.any { it.id == file.id && it.name == "$prefix-renamed.bin" })
        client.trash(file.id)
        assertTrue(client.library(trash = true).items.any { it.id == file.id })
        client.restore(file.id)
        assertArrayEquals(bytes, client.download(file.id))
        try { client.trash(folder.id); fail("nonempty folders must be rejected") }
        catch (failure: ClientException) { assertEquals(409, failure.status) }
        client.move(file.id, null)
        client.trash(file.id); client.trash(folder.id)
    }
}
