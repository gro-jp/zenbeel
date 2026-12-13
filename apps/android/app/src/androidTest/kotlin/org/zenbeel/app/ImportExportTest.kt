// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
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

    @Test fun scanPdfPreservesActualPageCountAndPageOrder() {
        val images = listOf(Color.RED, Color.BLUE).map { color ->
            Bitmap.createBitmap(20, 30, Bitmap.Config.ARGB_8888).apply { eraseColor(color) }
        }
        val file = File.createTempFile("scan-pages", ".pdf", InstrumentationRegistry.getInstrumentation().targetContext.cacheDir)
        try {
            file.writeBytes(ScanPdf.make(images))
            PdfRenderer(ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)).use { renderer ->
                assertEquals(2, renderer.pageCount)
                listOf(Color.RED, Color.BLUE).forEachIndexed { index, color ->
                    renderer.openPage(index).use { page ->
                        val rendered = Bitmap.createBitmap(612, 792, Bitmap.Config.ARGB_8888)
                        try {
                            page.render(rendered, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                            assertEquals(color, rendered.getPixel(306, 396))
                        } finally { rendered.recycle() }
                    }
                }
            }
        } finally { file.delete(); images.forEach { it.recycle() } }
    }

    @Test fun scanRejectsMoreThanFivePages() {
        val bitmap = Bitmap.createBitmap(20, 30, Bitmap.Config.ARGB_8888)
        try {
            assertTrue(ScanPdf.make(List(5) { bitmap }).isNotEmpty())
            assertThrows(IllegalArgumentException::class.java) { ScanPdf.make(List(6) { bitmap }) }
        } finally { bitmap.recycle() }
    }

    @Test fun capturedImagesAreSampledBeforeRotationAndInvalidImagesFail() {
        val source = Bitmap.createBitmap(2400, 1200, Bitmap.Config.ARGB_8888).apply { eraseColor(Color.RED) }
        val encoded = ByteArrayOutputStream().apply { source.compress(Bitmap.CompressFormat.JPEG, 95, this) }.toByteArray()
        source.recycle()
        val page = ScanImage.decode(encoded, 90)
        try {
            assertEquals(600, page.width)
            assertEquals(1200, page.height)
            assertTrue(page.allocationByteCount <= org.zenbeel.core.ScanSession.MAX_PAGE_BYTES)
        } finally { page.recycle() }
        assertThrows(IllegalArgumentException::class.java) { ScanImage.decode(byteArrayOf(1, 2, 3), 0) }
        assertThrows(IllegalArgumentException::class.java) { ScanImage.decode(encoded, 45) }
    }

    @Test fun scannedPdfDoesNotRetainSourceLocationMetadata() {
        val source = Bitmap.createBitmap(20, 30, Bitmap.Config.ARGB_8888).apply { eraseColor(Color.GREEN) }
        val file = File.createTempFile("scan-privacy", ".jpg", InstrumentationRegistry.getInstrumentation().targetContext.cacheDir)
        try {
            file.outputStream().use { source.compress(Bitmap.CompressFormat.JPEG, 95, it) }
            ExifInterface(file).apply { setLatLong(35.0, 139.0); setAttribute(ExifInterface.TAG_USER_COMMENT, "scanner-private-location"); saveAttributes() }
            assertNotNull(ExifInterface(file).latLong)
            val page = ScanImage.decode(file.readBytes(), 0)
            try { assertFalse(ScanPdf.make(listOf(page)).decodeToString().contains("scanner-private-location")) }
            finally { page.recycle() }
        } finally { source.recycle(); file.delete() }
    }

    @Test fun displayedPreviewSurvivesReleasingThePdfImage() {
        val source = Bitmap.createBitmap(20, 30, Bitmap.Config.ARGB_8888).apply { eraseColor(Color.RED) }
        val encoded = ByteArrayOutputStream().apply { source.compress(Bitmap.CompressFormat.JPEG, 95, this) }.toByteArray()
        source.recycle()
        val page = ScanImage.capture(encoded, 0)
        assertNotSame(page.image, page.preview)
        assertTrue(page.byteSize <= org.zenbeel.core.ScanSession.MAX_PAGE_BYTES)
        page.close()
        page.close()
        assertTrue(page.image.isRecycled)
        assertFalse(page.preview.isRecycled)
        assertTrue(Color.red(page.preview.getPixel(10, 15)) > 250)
    }
}
