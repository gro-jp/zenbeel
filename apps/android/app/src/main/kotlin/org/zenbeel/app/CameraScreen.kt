// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import android.graphics.BitmapFactory
import android.graphics.Matrix
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner

@Composable fun CameraScreen(onCancel: () -> Unit, onScan: (ByteArray) -> Unit, onError: (String) -> Unit) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current
    val preview = remember { PreviewView(context) }
    val capture = remember { ImageCapture.Builder().setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY).build() }
    var ready by remember { mutableStateOf(false) }
    var capturing by remember { mutableStateOf(false) }
    DisposableEffect(lifecycle) {
        val future = ProcessCameraProvider.getInstance(context)
        var provider: ProcessCameraProvider? = null
        var disposed = false
        future.addListener({
            if (!disposed) {
                try {
                    val camera = future.get(); provider = camera
                    val viewfinder = Preview.Builder().build().also { it.surfaceProvider = preview.surfaceProvider }
                    camera.bindToLifecycle(lifecycle, CameraSelector.DEFAULT_BACK_CAMERA, viewfinder, capture)
                    ready = true
                } catch (_: Exception) { onError("The camera is unavailable. You can import a photo instead.") }
            }
        }, ContextCompat.getMainExecutor(context))
        onDispose { disposed = true; ready = false; provider?.unbindAll() }
    }
    Column(Modifier.fillMaxSize().safeDrawingPadding().semantics { testTagsAsResourceId = true }) {
        Text("Scan a document", style = MaterialTheme.typography.headlineSmall, modifier = Modifier.padding(20.dp))
        Text("Keep the page flat and fill the frame. This first scanner saves one page as a PDF.", modifier = Modifier.padding(horizontal = 20.dp))
        AndroidView(factory = { preview }, modifier = Modifier.weight(1f).fillMaxWidth())
        Row(Modifier.padding(20.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            OutlinedButton(onCancel, enabled = !capturing) { Text("Cancel") }
            Button({
                capturing = true
                capture.takePicture(ContextCompat.getMainExecutor(context), object : ImageCapture.OnImageCapturedCallback() {
                    override fun onCaptureSuccess(image: ImageProxy) {
                        try {
                            val buffer = image.planes[0].buffer
                            val bytes = ByteArray(buffer.remaining()).also { buffer.get(it) }
                            val bitmap = requireNotNull(BitmapFactory.decodeByteArray(bytes, 0, bytes.size))
                            val rotation = Matrix().apply { postRotate(image.imageInfo.rotationDegrees.toFloat()) }
                            val upright = android.graphics.Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, rotation, true)
                            val pdf = ScanPdf.make(listOf(upright))
                            if (upright !== bitmap) upright.recycle()
                            bitmap.recycle(); onScan(pdf)
                        } catch (_: Exception) { onError("The scan could not be prepared. Try a smaller page or import a file.") }
                        finally { image.close(); capturing = false }
                    }
                    override fun onError(exception: ImageCaptureException) { capturing = false; onError("The camera could not capture the page. Please try again.") }
                })
            }, enabled = ready && !capturing, modifier = Modifier.testTag("capture_scan")) { Text(if (!ready) "Starting camera…" else if (capturing) "Preparing…" else "Capture page") }
        }
    }
}
