// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import androidx.core.graphics.scale
import org.zenbeel.core.InputRules
import org.zenbeel.core.ScanSession

class CapturedScanPage(val image: Bitmap, val preview: Bitmap) : AutoCloseable {
    val byteSize: Long = image.allocationByteCount.toLong() + preview.allocationByteCount
    override fun close() {
        if (!image.isRecycled) image.recycle()
        // Compose/RenderThread may still draw the independent preview this frame.
        // Its memory is reclaimed after both the UI and session release it.
    }
}

object ScanImage {
    fun decode(bytes: ByteArray, rotation: Int): Bitmap {
        require(rotation in setOf(0, 90, 180, 270)) { "Invalid camera rotation." }
        InputRules.size(bytes.size)
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
        require(bounds.outWidth > 0 && bounds.outHeight > 0) { "The camera image could not be decoded." }
        var sample = 1
        val edge = maxOf(bounds.outWidth, bounds.outHeight).toLong()
        while ((edge + sample - 1) / sample > ScanSession.MAX_IMAGE_EDGE) sample *= 2
        val options = BitmapFactory.Options().apply {
            inSampleSize = sample; inPreferredConfig = Bitmap.Config.ARGB_8888; inScaled = false
        }
        val decoded = requireNotNull(BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options))
        try {
            require(maxOf(decoded.width, decoded.height) <= ScanSession.MAX_IMAGE_EDGE)
            val upright = if (rotation == 0) decoded else Bitmap.createBitmap(decoded, 0, 0, decoded.width, decoded.height,
                Matrix().apply { postRotate(rotation.toFloat()) }, true)
            if (upright !== decoded) decoded.recycle()
            return upright
        } catch (error: Exception) { decoded.recycle(); throw error }
    }

    fun capture(bytes: ByteArray, rotation: Int): CapturedScanPage {
        val image = decode(bytes, rotation)
        try {
            val scale = minOf(1f, ScanSession.MAX_PREVIEW_EDGE.toFloat() / maxOf(image.width, image.height))
            val scaled = image.scale(maxOf(1, (image.width * scale).toInt()), maxOf(1, (image.height * scale).toInt()))
            val preview = if (scaled === image) requireNotNull(image.copy(Bitmap.Config.ARGB_8888, false)) else scaled
            return CapturedScanPage(image, preview)
        } catch (error: Exception) { image.recycle(); throw error }
    }
}
