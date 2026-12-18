// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.nio.ByteBuffer

/** One private copy, shared by review and confirmed requests without exposing mutable bytes. */
internal class UploadContent(source: ByteArray) {
    val size = source.size.also(InputRules::size)
    private val bytes = source.copyOf()
    fun multipart(name: String, folder: String?, boundary: String) = Multipart.file(name, bytes, folder, boundary)
    fun copyBytes() = bytes.copyOf()
    fun writeTo(destination: ByteBuffer) { destination.put(bytes) }
}
