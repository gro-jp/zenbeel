// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import android.graphics.Bitmap
import androidx.activity.compose.BackHandler
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.zenbeel.core.InputRules
import org.zenbeel.core.ScanSession

@Composable fun CameraScreen(onCancel: () -> Unit, onScan: (ByteArray) -> Unit, onError: (String) -> Unit, onActivity: (String) -> Unit) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current
    val scope = rememberCoroutineScope()
    val preview = remember { PreviewView(context) }
    val viewfinder = remember { Preview.Builder().build().also { it.surfaceProvider = preview.surfaceProvider } }
    val capture = remember { ImageCapture.Builder().setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY).build() }
    val session = remember { ScanSession<CapturedScanPage>({ it.byteSize }, { it.close() }) }
    var revision by remember { mutableIntStateOf(0) }
    var live by remember { mutableStateOf(true) }
    var ready by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    var reviewId by remember { mutableStateOf<Long?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    val pages = remember(revision) { session.pages }
    val reviewed = pages.firstOrNull { it.id == reviewId }
    val cancel = { live = false; session.close(); onActivity("scan_cancel"); onCancel() }
    BackHandler(onBack = cancel)
    DisposableEffect(lifecycle) {
        val future = ProcessCameraProvider.getInstance(context)
        var provider: ProcessCameraProvider? = null
        var disposed = false
        future.addListener({
            if (!disposed && live) {
                try {
                    val camera = future.get(); provider = camera
                    camera.bindToLifecycle(lifecycle, CameraSelector.DEFAULT_BACK_CAMERA, viewfinder, capture)
                    ready = true
                } catch (_: Exception) { onError("The camera is unavailable. You can import a photo instead.") }
            }
        }, ContextCompat.getMainExecutor(context))
        onDispose { disposed = true; live = false; session.close(); provider?.unbind(viewfinder, capture) }
    }
    fun captureFailed() {
        session.failCapture(); revision++
        if (live) { error = "The page could not be captured. Please try again."; onActivity("scan_error") }
    }
    Column(Modifier.fillMaxSize().safeDrawingPadding().semantics { testTagsAsResourceId = true }) {
        Row(Modifier.fillMaxWidth().padding(16.dp), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("Scan a document", style = MaterialTheme.typography.titleLarge)
            Text("${pages.size} / ${ScanSession.MAX_PAGES} pages", Modifier.testTag("scan_page_count"))
        }
        Text("Keep each page flat. Tap a thumbnail to review, rotate, reorder or remove it.", Modifier.padding(horizontal = 16.dp))
        Box(Modifier.weight(1f).fillMaxWidth().padding(vertical = 8.dp)) {
            AndroidView(factory = { preview }, modifier = Modifier.fillMaxSize())
            if (reviewed != null) ScanPagePreview(reviewed.value.preview, reviewed.quarterTurns, "Page ${pages.indexOf(reviewed) + 1}",
                Modifier.fillMaxSize().background(MaterialTheme.colorScheme.surface).testTag("reviewed_scan_page"))
        }
        if (reviewed != null) {
            val position = pages.indexOf(reviewed)
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("Page ${position + 1} of ${pages.size}", Modifier.testTag("scan_review_position"))
                Text("Rotation ${reviewed.quarterTurns * 90}°", Modifier.testTag("scan_page_rotation"))
            }
            Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), horizontalArrangement = Arrangement.SpaceEvenly) {
                TextButton({
                    if (session.rotateClockwise(reviewed.id)) { revision++; onActivity("scan_rotate") }
                }, enabled = !session.busy, modifier = Modifier.testTag("rotate_scan_page")) { Text("Rotate 90°") }
                TextButton({
                    if (session.moveEarlier(reviewed.id)) { revision++; onActivity("scan_move_earlier") }
                }, enabled = !session.busy && position > 0, modifier = Modifier.testTag("move_scan_earlier")) { Text("Earlier") }
                TextButton({
                    if (session.moveLater(reviewed.id)) { revision++; onActivity("scan_move_later") }
                }, enabled = !session.busy && position < pages.lastIndex, modifier = Modifier.testTag("move_scan_later")) { Text("Later") }
            }
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                TextButton({ reviewId = null; onActivity("scan_camera") }, enabled = !session.busy) { Text("Back to camera") }
                TextButton({
                    if (session.remove(reviewed.id)) { reviewId = null; error = null; revision++; onActivity("scan_remove") }
                }, enabled = !session.busy, modifier = Modifier.testTag("remove_scan_page_${reviewed.id}")) { Text("Remove page ${position + 1}") }
            }
        }
        if (pages.isNotEmpty()) LazyRow(Modifier.fillMaxWidth(), contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            itemsIndexed(pages, key = { _, page -> page.id }) { index, page ->
                OutlinedButton({ reviewId = page.id; onActivity("scan_review") }, enabled = !session.busy,
                    modifier = Modifier.testTag("review_scan_page_${page.id}"), contentPadding = PaddingValues(6.dp)) {
                    ScanPagePreview(page.value.preview, page.quarterTurns, null, Modifier.size(40.dp, 50.dp))
                    Text("${index + 1}", Modifier.padding(start = 4.dp))
                }
            }
        }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(horizontal = 16.dp)) }
        Row(Modifier.fillMaxWidth().padding(12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(cancel, modifier = Modifier.weight(1f).testTag("cancel_scan")) { Text("Cancel") }
            Button({
                if (session.beginCapture()) {
                    revision++; error = null; onActivity("scan_capture")
                    capture.takePicture(ContextCompat.getMainExecutor(context), object : ImageCapture.OnImageCapturedCallback() {
                        override fun onCaptureSuccess(image: ImageProxy) {
                            if (!live) { image.close(); return }
                            val bytes: ByteArray
                            val rotation: Int
                            try {
                                val buffer = image.planes[0].buffer
                                InputRules.size(buffer.remaining())
                                bytes = ByteArray(buffer.remaining()).also { buffer.get(it) }
                                rotation = image.imageInfo.rotationDegrees
                            } catch (_: Exception) { captureFailed(); return }
                            finally { image.close() }
                            scope.launch {
                                var decoded: CapturedScanPage? = null
                                try {
                                    withContext(Dispatchers.Default) { decoded = ScanImage.capture(bytes, rotation) }
                                    val page = requireNotNull(decoded); decoded = null
                                    if (session.completeCapture(page)) { revision++; onActivity("scan_page_added") }
                                    else captureFailed()
                                } catch (cancelled: CancellationException) { throw cancelled }
                                catch (_: Exception) { captureFailed() }
                                finally { decoded?.close() }
                            }
                        }
                        override fun onError(exception: ImageCaptureException) { captureFailed() }
                    })
                }
            }, enabled = ready && session.canCapture && reviewed == null, modifier = Modifier.weight(1f).testTag("capture_scan")) {
                Text(if (!ready) "Starting…" else if (session.busy && !saving) "Capturing…" else "Capture")
            }
            Button({
                session.beginSave()?.let { borrowed ->
                    val rotations = session.pages.map { it.quarterTurns }
                    revision++; saving = true; error = null; onActivity("scan_save")
                    scope.launch {
                        try {
                            val pdf = withContext(Dispatchers.Default) { ScanPdf.make(borrowed.map { it.image }, rotations) }
                            val deliver = session.finishSave(true)
                            if (live && deliver) onScan(pdf)
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { if (live) { error = "The PDF could not be saved. Remove a page and try again (25 MiB maximum)."; onActivity("scan_error") } }
                        finally { session.finishSave(false); saving = false; revision++ }
                    }
                }
            }, enabled = session.canSave, modifier = Modifier.weight(1f).testTag("save_scan")) { Text(if (saving) "Saving…" else "Save PDF") }
        }
    }
}

@Composable private fun ScanPagePreview(bitmap: Bitmap, quarterTurns: Int, description: String?, modifier: Modifier) {
    BoxWithConstraints(modifier, contentAlignment = Alignment.Center) {
        val sideways = quarterTurns % 2 == 1
        Image(bitmap.asImageBitmap(), description,
            Modifier.requiredSize(if (sideways) maxHeight else maxWidth, if (sideways) maxWidth else maxHeight)
                .graphicsLayer { rotationZ = quarterTurns * 90f }, contentScale = ContentScale.Fit)
    }
}
