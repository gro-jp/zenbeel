// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.OutputStream

/** Reject an oversized write before growing the buffer or appending partial data. */
class BoundedOutput(private val limit: Int) : OutputStream() {
    private val bytes = ByteArrayOutputStream()
    init { require(limit >= 0) }
    override fun write(value: Int) {
        ensureCapacity(1)
        bytes.write(value)
    }
    override fun write(value: ByteArray, offset: Int, length: Int) {
        if (offset < 0 || length < 0 || offset > value.size - length) throw IndexOutOfBoundsException()
        ensureCapacity(length)
        bytes.write(value, offset, length)
    }
    private fun ensureCapacity(length: Int) {
        if (length > limit - bytes.size()) throw IOException("The PDF must be 25 MiB or smaller. Remove a page and try again.")
    }
    fun toByteArray(): ByteArray = bytes.toByteArray()
}
