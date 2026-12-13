// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import org.junit.Assert.*
import org.junit.Test

class ScanSessionTest {
    private class Page(val name: String, val bytes: Long = 100) { var releases = 0 }
    private fun session() = ScanSession<Page>({ it.bytes }, { it.releases++ })
    private fun capture(session: ScanSession<Page>, page: Page) {
        assertTrue(session.beginCapture())
        assertTrue(session.completeCapture(page))
    }

    @Test fun reviewPreservesOrderAndRemovalReleasesOnlyItsPage() {
        val session = session()
        val pages = listOf(Page("first"), Page("remove"), Page("last"))
        pages.forEach { capture(session, it) }
        val id = session.pages[1].id
        assertTrue(session.remove(id))
        assertFalse(session.remove(id))
        assertEquals(listOf("first", "last"), session.pages.map { it.value.name })
        assertEquals(listOf(0, 1, 0), pages.map { it.releases })
        assertEquals(listOf("first", "last"), session.beginSave()!!.map { it.name })
        assertTrue(session.finishSave(success = true))
        assertTrue(session.pages.isEmpty())
        session.close()
        assertEquals(listOf(1, 1, 1), pages.map { it.releases })
    }

    @Test fun fivePagesAreAllowedAndRemovalMakesSpaceForAnother() {
        val session = session()
        repeat(5) { capture(session, Page("$it", ScanSession.MAX_PAGE_BYTES)) }
        assertFalse(session.canCapture)
        assertFalse(session.beginCapture())
        assertEquals(5, session.beginSave()!!.size)
        assertTrue(session.finishSave(success = false))
        assertTrue(session.remove(session.pages[0].id))
        capture(session, Page("replacement", ScanSession.MAX_PAGE_BYTES))
        assertEquals(listOf("1", "2", "3", "4", "replacement"), session.pages.map { it.value.name })
        session.close()
    }

    @Test fun emptyAndConcurrentOperationsCannotSaveOrMutate() {
        val session = session()
        assertNull(session.beginSave())
        assertTrue(session.beginCapture())
        assertFalse(session.beginCapture())
        assertNull(session.beginSave())
        val page = Page("first")
        assertTrue(session.completeCapture(page))
        val id = session.pages.single().id
        assertNotNull(session.beginSave())
        assertFalse(session.beginCapture())
        assertFalse(session.remove(id))
        assertNull(session.beginSave())
        assertTrue(session.finishSave(success = false))
        assertEquals(0, page.releases)
        session.close()
    }

    @Test fun invalidPageBudgetsAreRejectedWithoutLosingPreviousPages() {
        val session = session()
        capture(session, Page("keep"))
        for (size in listOf(0L, -1L, ScanSession.MAX_PAGE_BYTES + 1)) {
            val rejected = Page("invalid", size)
            assertTrue(session.beginCapture())
            assertFalse(session.completeCapture(rejected))
            assertEquals(1, rejected.releases)
            assertEquals(listOf("keep"), session.pages.map { it.value.name })
        }
        session.close()
    }

    @Test fun cancellationDiscardsPendingCameraResultsAndNeverReopens() {
        val session = session()
        val first = Page("first")
        capture(session, first)
        assertTrue(session.beginCapture())
        session.close()
        val late = Page("late")
        assertFalse(session.completeCapture(late))
        assertEquals(1, first.releases)
        assertEquals(1, late.releases)
        assertFalse(session.beginCapture())
        assertNull(session.beginSave())
        assertTrue(session.pages.isEmpty())
    }

    @Test fun cancellationDuringEncodingDefersReleaseAndSuppressesDelivery() {
        val session = session()
        val page = Page("encoding")
        capture(session, page)
        assertEquals(listOf(page), session.beginSave())
        session.close()
        assertEquals(0, page.releases)
        assertFalse(session.finishSave(success = true))
        assertEquals(1, page.releases)
        assertFalse(session.finishSave(success = true))
        session.close()
        assertEquals(1, page.releases)
    }

    @Test fun failedCaptureCanBeRetriedAndUnsolicitedImagesAreReleased() {
        val session = session()
        assertTrue(session.beginCapture())
        session.failCapture()
        val unsolicited = Page("unexpected")
        assertFalse(session.completeCapture(unsolicited))
        assertEquals(1, unsolicited.releases)
        capture(session, Page("retry"))
        session.close()
    }
}
