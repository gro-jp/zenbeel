// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

/** Main-thread owner of pending pages. Encoding borrows them until finishSave. */
class ScanSession<T>(private val sizeOf: (T) -> Long, private val release: (T) -> Unit) : AutoCloseable {
    companion object {
        const val MAX_PAGES = 5
        const val MAX_IMAGE_EDGE = 1600
        const val MAX_PREVIEW_EDGE = 640
        const val MAX_PAGE_BYTES = 4L * (MAX_IMAGE_EDGE * MAX_IMAGE_EDGE + MAX_PREVIEW_EDGE * MAX_PREVIEW_EDGE)
    }
    data class Page<T>(val id: Long, val value: T, val quarterTurns: Int = 0)
    private val entries = mutableListOf<Page<T>>()
    private var nextId = 1L
    private var closed = false
    private var capturing = false
    private var saving = false
    val pages: List<Page<T>> get() = entries.toList()
    val busy: Boolean get() = capturing || saving
    val canCapture: Boolean get() = !closed && !busy && entries.size < MAX_PAGES
    val canSave: Boolean get() = !closed && !busy && entries.isNotEmpty()

    fun beginCapture(): Boolean {
        if (!canCapture) return false
        capturing = true
        return true
    }

    fun completeCapture(page: T): Boolean {
        if (closed || !capturing) { release(page); return false }
        capturing = false
        if (sizeOf(page) !in 1..MAX_PAGE_BYTES || entries.size >= MAX_PAGES) {
            release(page)
            return false
        }
        entries.add(Page(nextId++, page))
        return true
    }

    fun failCapture() { capturing = false }

    fun rotateClockwise(id: Long): Boolean {
        if (closed || busy) return false
        val index = entries.indexOfFirst { it.id == id }
        if (index < 0) return false
        val page = entries[index]
        entries[index] = page.copy(quarterTurns = (page.quarterTurns + 1) % 4)
        return true
    }

    fun moveEarlier(id: Long) = move(id, -1)
    fun moveLater(id: Long) = move(id, 1)

    private fun move(id: Long, offset: Int): Boolean {
        if (closed || busy) return false
        val index = entries.indexOfFirst { it.id == id }
        val destination = index + offset
        if (index < 0 || destination !in entries.indices) return false
        val page = entries.removeAt(index)
        entries.add(destination, page)
        return true
    }

    fun remove(id: Long): Boolean {
        if (closed || busy) return false
        val page = entries.firstOrNull { it.id == id } ?: return false
        entries.remove(page)
        release(page.value)
        return true
    }

    fun beginSave(): List<T>? {
        if (!canSave) return null
        saving = true
        return entries.map { it.value }
    }

    /** False means the owner was cancelled and the result must not be uploaded. */
    fun finishSave(success: Boolean): Boolean {
        if (!saving) return false
        saving = false
        val deliver = !closed
        if (success || closed) close()
        return deliver
    }

    override fun close() {
        closed = true
        capturing = false
        // A background PDF encoder may still be reading these images.
        if (!saving) { entries.forEach { release(it.value) }; entries.clear() }
    }
}
