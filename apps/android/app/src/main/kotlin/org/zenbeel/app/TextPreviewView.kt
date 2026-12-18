// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import org.zenbeel.core.TextPreview

@Composable fun TextPreviewView(preview: TextPreview, close: () -> Unit) {
    Dialog(onDismissRequest = close, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(modifier = Modifier.widthIn(max = 720.dp).fillMaxWidth(0.94f).fillMaxHeight(0.9f)
            .semantics { testTagsAsResourceId = true }, shape = MaterialTheme.shapes.large) {
            Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text("Text preview", style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
                    TextButton(close, modifier = Modifier.testTag("close_preview")) { Text("Close") }
                }
                Text(preview.name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.testTag("preview_name"))
                Text("UTF-8 · " + preview.byteSize + " bytes", style = MaterialTheme.typography.bodySmall)
                SelectionContainer(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())) {
                    if (preview.text.isEmpty()) Text("This file is empty.", modifier = Modifier.testTag("preview_empty"))
                    else Text(preview.text, fontFamily = FontFamily.Monospace, modifier = Modifier.testTag("preview_content"))
                }
            }
        }
    }
}
