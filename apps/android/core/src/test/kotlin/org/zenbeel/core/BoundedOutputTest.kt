// SPDX-License-Identifier: MIT OR Apache-2.0
package org.zenbeel.core

import java.io.IOException
import org.junit.Assert.*
import org.junit.Test

class BoundedOutputTest {
    @Test fun exactLimitIsAllowedAndOverflowNeverAppendsPartialBytes() {
        val output = BoundedOutput(4)
        output.write(byteArrayOf(0, 1, 2), 1, 2)
        output.write(3)
        output.write(4)
        assertArrayEquals(byteArrayOf(1, 2, 3, 4), output.toByteArray())
        assertThrows(IOException::class.java) { output.write(5) }
        assertThrows(IOException::class.java) { output.write(byteArrayOf(6, 7)) }
        assertArrayEquals(byteArrayOf(1, 2, 3, 4), output.toByteArray())
    }

    @Test fun invalidSlicesDoNotChangeTheOutput() {
        val output = BoundedOutput(4)
        assertThrows(IndexOutOfBoundsException::class.java) { output.write(byteArrayOf(1), 1, 1) }
        assertThrows(IndexOutOfBoundsException::class.java) { output.write(byteArrayOf(1), -1, 1) }
        assertThrows(IndexOutOfBoundsException::class.java) { output.write(byteArrayOf(1), 0, -1) }
        assertTrue(output.toByteArray().isEmpty())
    }
}
