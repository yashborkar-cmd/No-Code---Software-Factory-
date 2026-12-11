package com.acme.leave;

import java.time.LocalDate;
import java.time.temporal.ChronoUnit;

public final class Leave {
    private Leave() {}

    public static long daysRequested(LocalDate start, LocalDate end) {
        if (end.isBefore(start)) {
            throw new IllegalArgumentException("end before start");
        }
        return ChronoUnit.DAYS.between(start, end) + 1;
    }

    public static boolean overlaps(LocalDate aStart, LocalDate aEnd, LocalDate bStart, LocalDate bEnd) {
        return aStart.isBefore(bEnd) && bStart.isBefore(aEnd); // bug: touching ranges
    }
}
