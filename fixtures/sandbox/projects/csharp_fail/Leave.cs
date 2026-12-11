namespace Leave;

public static class LeaveRules
{
    public static int DaysRequested(DateOnly start, DateOnly end)
    {
        if (end < start) throw new ArgumentException("end before start");
        return end.DayNumber - start.DayNumber + 1;
    }

    public static bool Overlaps(DateOnly aStart, DateOnly aEnd, DateOnly bStart, DateOnly bEnd)
        => aStart < bEnd && bStart < aEnd; // bug: touching ranges
}
