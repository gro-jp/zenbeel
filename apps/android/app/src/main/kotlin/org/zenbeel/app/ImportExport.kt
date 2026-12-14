// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import android.content.ContentProvider
import android.content.ContentValues
import android.database.Cursor
import android.database.MatrixCursor
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.graphics.RectF
import android.graphics.pdf.PdfDocument
import android.net.Uri
import androidx.core.net.toUri
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import android.webkit.MimeTypeMap
import androidx.exifinterface.media.ExifInterface
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.FileNotFoundException
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import kotlin.concurrent.thread
import org.zenbeel.core.InputRules
import org.zenbeel.core.BoundedOutput
import org.zenbeel.core.ScanSession

data class SharePayload(val name: String, val bytes: ByteArray, val mime: String) {
    companion object {
        fun prepare(name: String, bytes: ByteArray): SharePayload {
            val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
            if (bitmap != null) {
                val exif = ExifInterface(ByteArrayInputStream(bytes))
                val matrix = Matrix().apply {
                    if (exif.isFlipped) postScale(-1f, 1f)
                    postRotate(exif.rotationDegrees.toFloat())
                }
                val clean = Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, matrix, true)
                val output = ByteArrayOutputStream()
                check(clean.compress(Bitmap.CompressFormat.PNG, 100, output))
                if (clean !== bitmap) clean.recycle()
                bitmap.recycle()
                return SharePayload(name.substringBeforeLast('.', name) + ".png", output.toByteArray(), "image/png")
            }
            val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substringAfterLast('.', "").lowercase()) ?: "application/octet-stream"
            require(!mime.startsWith("image/")) { "This image cannot be safely prepared for sharing." }
            return SharePayload(name, bytes, mime)
        }
    }
}
object ScanPdf {
    fun make(images: List<Bitmap>, quarterTurns: List<Int> = List(images.size) { 0 }): ByteArray {
        require(images.size in 1..ScanSession.MAX_PAGES) { "Scan between one and five pages." }
        require(quarterTurns.size == images.size && quarterTurns.all { it in 0..3 }) { "Each page needs a valid quarter-turn rotation." }
        require(images.all { !it.isRecycled && maxOf(it.width, it.height) <= ScanSession.MAX_IMAGE_EDGE }) { "A scan image is too large." }
        val output = BoundedOutput(InputRules.MAX_BYTES)
        val pdf = PdfDocument()
        try {
            images.forEachIndexed { index, image ->
                val page = pdf.startPage(PdfDocument.PageInfo.Builder(612, 792, index + 1).create())
                val turns = quarterTurns[index]
                val rotatedWidth = if (turns % 2 == 0) image.width else image.height
                val rotatedHeight = if (turns % 2 == 0) image.height else image.width
                val scale = minOf(572f / rotatedWidth, 752f / rotatedHeight)
                val width = image.width * scale; val height = image.height * scale
                page.canvas.drawColor(android.graphics.Color.WHITE)
                page.canvas.save()
                page.canvas.translate(306f, 396f)
                page.canvas.rotate(turns * 90f)
                page.canvas.drawBitmap(image, null, RectF(-width / 2, -height / 2, width / 2, height / 2), null)
                page.canvas.restore()
                pdf.finishPage(page)
            }
            pdf.writeTo(output)
        } finally { pdf.close() }
        return output.toByteArray().also { InputRules.size(it.size) }
    }
}

/** Read-only, short-lived share grants. Original file bytes never enter a disk cache. */
class ExportProvider : ContentProvider() {
    companion object {
        private data class Entry(val payload: SharePayload, val expires: Long)
        private val entries = ConcurrentHashMap<String, Entry>()
        fun add(payload: SharePayload): Uri {
            entries.entries.removeIf { it.value.expires < System.currentTimeMillis() }
            entries.clear() // At most one explicit system share is active.
            val id = UUID.randomUUID().toString()
            entries[id] = Entry(payload, System.currentTimeMillis() + 10 * 60 * 1000)
            return "content://org.zenbeel.app.export/$id".toUri()
        }
    }
    private fun payload(uri: Uri): SharePayload {
        val entry = entries[uri.lastPathSegment] ?: throw FileNotFoundException("This share has expired.")
        if (entry.expires < System.currentTimeMillis()) { entries.remove(uri.lastPathSegment); throw FileNotFoundException("This share has expired.") }
        return entry.payload
    }
    override fun onCreate() = true
    override fun getType(uri: Uri): String = payload(uri).mime
    override fun query(uri: Uri, projection: Array<out String>?, selection: String?, selectionArgs: Array<out String>?, sortOrder: String?): Cursor {
        val payload = payload(uri)
        val columns = projection ?: arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE)
        return MatrixCursor(columns).apply { addRow(columns.map { when (it) { OpenableColumns.DISPLAY_NAME -> payload.name; OpenableColumns.SIZE -> payload.bytes.size; else -> null } }) }
    }
    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor {
        if (mode != "r") throw FileNotFoundException("Read-only share.")
        val bytes = payload(uri).bytes
        val pipe = ParcelFileDescriptor.createPipe()
        thread(name = "zenbeel-share") {
            try { ParcelFileDescriptor.AutoCloseOutputStream(pipe[1]).use { it.write(bytes) } }
            catch (_: java.io.IOException) { /* Recipient cancelled its explicit share. */ }
        }
        return pipe[0]
    }
    override fun insert(uri: Uri, values: ContentValues?): Uri? = throw UnsupportedOperationException("Read only")
    override fun update(uri: Uri, values: ContentValues?, selection: String?, selectionArgs: Array<out String>?): Int = throw UnsupportedOperationException("Read only")
    override fun delete(uri: Uri, selection: String?, selectionArgs: Array<out String>?): Int = throw UnsupportedOperationException("Read only")
}
