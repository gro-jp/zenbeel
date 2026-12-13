// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.net.URI
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

private val session = HttpResult(200, """{"csrf":"test-token","mode":"local","version":"0.0.2"}""".toByteArray())
private val emptyLibrary = HttpResult(200, """{"items":[],"folders":[],"parent":null,"total_files":0,"total_bytes":0,"trash_count":0,"search":"","trash":false}""".toByteArray())
private class RecordingTransport(vararg responses: HttpResult) : HttpTransport {
    val requests = mutableListOf<HttpRequest>()
    val pending = responses.toMutableList()
    override suspend fun send(request: HttpRequest): HttpResult {
        requests += request
        if (request.url.path == "/api/v1/rum") return HttpResult(202, byteArrayOf())
        if (pending.isEmpty()) throw java.io.IOException("offline")
        return pending.removeAt(0)
    }
}

class ClientTest {
    @Test fun localAddressPolicy() {
        listOf("http://127.0.0.1:7140", "http://localhost:7140/", "http://[::1]:7140").forEach {
            assertEquals(7140, Endpoint(it).uri.port)
        }
        listOf("http://192.168.1.1", "https://example.org", "http://localhost.evil", "http://user:pass@localhost", "http://localhost/path", "http://localhost?q=x", "http://localhost#x", "file:///etc/passwd").forEach {
            assertThrows(ClientException::class.java) { Endpoint(it) }
        }
    }
    @Test fun unicodeNamesAndExactUploadBoundary() {
        assertEquals("家族.txt", InputRules.name("  家族.txt  "))
        assertEquals(200, InputRules.name("é".repeat(200)).length)
        listOf("", "..", "x/y", "x\\y", "x\ny", "a".repeat(201)).forEach {
            assertThrows(ClientException::class.java) { InputRules.name(it) }
        }
        InputRules.size(0); InputRules.size(25 * 1024 * 1024)
        assertThrows(ClientException::class.java) { InputRules.size(25 * 1024 * 1024 + 1) }
    }
    @Test fun traceHeadersAndQueriesExcludePrivateNamesFromTelemetry() = runBlocking {
        val transport = RecordingTransport(session, emptyLibrary)
        val client = LibraryClient("http://127.0.0.1:7140", transport)
        assertTrue(client.library(search = "a&b + 家族", trash = true).items.isEmpty())
        val request = transport.requests.first { it.url.path == "/api/v1/items" }
        assertTrue(request.url.rawQuery.contains("q=a%26b+%2B+%E5%AE%B6%E6%97%8F"))
        assertTrue(request.url.rawQuery.contains("trash=true"))
        assertEquals(55, request.headers["traceparent"]!!.length)
        assertTrue(request.headers["baggage"]!!.startsWith("rum.sessionId="))
        val event = transport.requests.last { it.url.path == "/api/v1/rum" }.body.decodeToString()
        assertTrue(event.contains("\"platform\":\"android\""))
        assertTrue(event.contains("/api/v1/items"))
        assertFalse(event.contains("家族"))
    }
    @Test fun csrfRefreshIsBoundedAndUnsafeFailuresAreNotRetried() = runBlocking {
        val transport = RecordingTransport(session, HttpResult(403, "{}".toByteArray()), session, HttpResult(503, "{}".toByteArray()))
        val client = LibraryClient("http://localhost:7140", transport)
        try { client.createFolder("Invoices"); fail("must expose failure") } catch (_: ClientException) { }
        assertEquals(2, transport.requests.count { it.url.path == "/api/v1/folders" })
        assertEquals(2, transport.requests.count { it.url.path == "/api/v1/session" })
        assertEquals("test-token", transport.requests.first { it.url.path == "/api/v1/folders" }.headers["x-zenbeel-csrf"])
    }
    @Test fun offlineMutationIsVisibleAndNeverAutomaticallyRetried() = runBlocking {
        val transport = RecordingTransport(session)
        val client = LibraryClient("http://localhost:7140", transport)
        try { client.createFolder("Offline"); fail("must expose offline state") } catch (_: ClientException) { }
        assertEquals(1, transport.requests.count { it.url.path == "/api/v1/folders" })
    }
    @Test fun multipartPreservesRawBytesAndRejectsHeaderInjection() {
        val bytes = byteArrayOf(0, -1, 13, 10, 42)
        val body = Multipart.file("家族.bin", bytes, null, "test-boundary")
        assertTrue(body.decodeToString().contains("filename=\"家族.bin\""))
        assertTrue(body.toList().windowed(bytes.size).any { it == bytes.toList() })
        assertTrue(body.decodeToString().endsWith("--test-boundary--\r\n"))
        assertTrue(Multipart.file("empty.bin", byteArrayOf(), null, "b").isNotEmpty())
        assertThrows(ClientException::class.java) { Multipart.file("bad\r\nname", bytes, null, "b") }
    }
}
