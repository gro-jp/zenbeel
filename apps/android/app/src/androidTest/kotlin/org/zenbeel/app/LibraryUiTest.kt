// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.app

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import org.junit.Rule
import org.junit.Test

class LibraryUiTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private fun waitFor(tag: String) {
        compose.waitUntil(30000) { compose.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty() }
    }
    private fun search(name: String) {
        compose.waitUntil(30000) { compose.onAllNodesWithTag("refresh").fetchSemanticsNodes().any { !it.config.contains(androidx.compose.ui.semantics.SemanticsProperties.Disabled) } }
        compose.onNodeWithTag("search_input").performTextReplacement(name)
        tap("search_button")
    }
    private fun tap(tag: String) {
        compose.waitUntil(30000) {
            compose.onAllNodesWithTag(tag).fetchSemanticsNodes().singleOrNull()?.let {
                !it.config.contains(androidx.compose.ui.semantics.SemanticsProperties.Disabled)
            } == true
        }
        compose.onNodeWithTag(tag).performClick()
    }
    @Test fun offlineNotesCanBeQueuedInspectedAndIndividuallyDiscarded() {
        tap("settings_tab")
        compose.onNodeWithTag("workspace_url").performTextReplacement("http://127.0.0.1:1")
        tap("connect_workspace")
        waitFor("error_message")
        tap("library_tab")
        val names = listOf("Queue-A-${System.currentTimeMillis()}.txt", "Queue-B-${System.currentTimeMillis()}.txt")
        for (name in names) {
            tap("new_note")
            compose.onNodeWithTag("name_input").performTextInput(name)
            compose.onNodeWithTag("note_body").performTextInput("Native queued bytes")
            tap("save_note")
            waitFor("upload_status")
        }
        tap("transfers_tab")
        compose.onNodeWithTag("transfer_count").assertTextContains("2 pending", substring = true)
        for (name in names.reversed()) {
            tap("transfer_$name")
            tap("discard_upload")
            tap("confirm_discard_upload")
        }
        compose.waitUntil(30000) {
            compose.onAllNodes(hasTestTag("transfer_count") and hasText("0 pending", substring = true)).fetchSemanticsNodes().isNotEmpty()
        }
        tap("settings_tab")
        compose.onNodeWithTag("workspace_url").performTextReplacement("http://127.0.0.1:7140")
        tap("connect_workspace")
        tap("library_tab")
    }
    @Test fun noteRenameTrashRestore() {
        val name = "Compose-${System.currentTimeMillis()}.txt"
        waitFor("new_note")
        tap("new_note")
        compose.onNodeWithTag("name_input").performTextInput(name)
        compose.onNodeWithTag("note_body").performTextInput("Native Compose bytes")
        tap("save_note")
        search(name)
        waitFor("item_$name")
        tap("item_$name")
        tap("preview_item")
        waitFor("preview_content")
        compose.onNodeWithTag("preview_content").assertTextEquals("Native Compose bytes")
        tap("close_preview")
        compose.onNodeWithTag("preview_content").assertDoesNotExist()
        tap("item_$name")
        tap("rename_item")
        compose.onNodeWithTag("name_input").performTextReplacement("Renamed-$name")
        tap("save_name")
        search("Renamed-$name")
        waitFor("item_Renamed-$name")
        tap("item_Renamed-$name")
        tap("trash_item")
        tap("trash_tab")
        search("Renamed-$name")
        waitFor("item_Renamed-$name")
        tap("item_Renamed-$name")
        tap("restore_item")
        tap("library_tab")
        search("Renamed-$name")
        waitFor("item_Renamed-$name")
        compose.onNodeWithTag("item_Renamed-$name").assertIsDisplayed()
    }
}
