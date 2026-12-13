// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import android.graphics.Bitmap
import android.graphics.Color
import androidx.exifinterface.media.ExifInterface
import androidx.test.platform.app.InstrumentationRegistry
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import org.junit.Assert.*
import org.junit.Test

class ImportExportTest {
    @Test fun sharedPhotoHasNoLocationOrExifAndDocumentsPreserveBytes() {
        val bitmap = Bitmap.createBitmap(4, 5, Bitmap.Config.ARGB_8888).apply { eraseColor(Color.GREEN) }
        val file = File.createTempFile("privacy", ".jpg", InstrumentationRegistry.getInstrumentation().targetContext.cacheDir)
        try {
            file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.JPEG, 100, it) }
            ExifInterface(file).apply { setLatLong(35.0, 139.0); setAttribute(ExifInterface.TAG_USER_COMMENT, "private location"); saveAttributes() }
            val shared = SharePayload.prepare("private.jpg", file.readBytes())
            val clean = ExifInterface(ByteArrayInputStream(shared.bytes))
            assertNull(clean.latLong)
            assertNull(clean.getAttribute(ExifInterface.TAG_USER_COMMENT))
            assertFalse(shared.bytes.decodeToString().contains("private location"))
            val bytes = byteArrayOf(0, -1, 13, 10, 99)
            assertArrayEquals(bytes, SharePayload.prepare("exact.bin", bytes).bytes)
            assertThrows(IllegalArgumentException::class.java) { SharePayload.prepare("corrupt.jpg", bytes) }
        } finally { file.delete(); bitmap.recycle() }
    }
    @Test fun scanCreatesPdfAndEmptyInputFails() {
        val bitmap = Bitmap.createBitmap(20, 30, Bitmap.Config.ARGB_8888)
        val bytes = ScanPdf.make(listOf(bitmap, bitmap))
        assertTrue(bytes.decodeToString().startsWith("%PDF-"))
        assertThrows(IllegalArgumentException::class.java) { ScanPdf.make(emptyList()) }
        bitmap.recycle()
    }
}
