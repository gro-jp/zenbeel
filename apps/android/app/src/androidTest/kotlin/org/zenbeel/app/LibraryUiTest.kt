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
