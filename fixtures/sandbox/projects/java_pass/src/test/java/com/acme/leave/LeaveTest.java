package com.acme.leave;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.time.LocalDate;
import org.junit.jupiter.api.Test;

class LeaveTest {
    @Test
    void AC_1_daysRequestedCountsBothEnds() {
        assertEquals(5, Leave.daysRequested(LocalDate.of(2026, 1, 5), LocalDate.of(2026, 1, 9)));
    }

    @Test
    void AC_1_endBeforeStartIsRejected() {
        assertThrows(IllegalArgumentException.class,
            () -> Leave.daysRequested(LocalDate.of(2026, 1, 9), LocalDate.of(2026, 1, 5)));
    }

    @Test
    void AC_2_overlappingLeavesAreDetected() {
        assertTrue(Leave.overlaps(LocalDate.of(2026, 1, 5), LocalDate.of(2026, 1, 9),
            LocalDate.of(2026, 1, 9), LocalDate.of(2026, 1, 12)));
    }
}
