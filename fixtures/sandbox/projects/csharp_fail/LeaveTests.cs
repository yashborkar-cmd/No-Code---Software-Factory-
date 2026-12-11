using Xunit;

namespace Leave.Tests;

public class LeaveTests
{
    [Fact]
    public void AC_1_DaysRequestedCountsBothEnds() =>
        Assert.Equal(5, LeaveRules.DaysRequested(new DateOnly(2026, 1, 5), new DateOnly(2026, 1, 9)));

    [Fact]
    public void AC_1_EndBeforeStartIsRejected() =>
        Assert.Throws<ArgumentException>(() =>
            LeaveRules.DaysRequested(new DateOnly(2026, 1, 9), new DateOnly(2026, 1, 5)));

    [Fact]
    public void AC_2_OverlappingLeavesAreDetected() =>
        Assert.True(LeaveRules.Overlaps(new DateOnly(2026, 1, 5), new DateOnly(2026, 1, 9),
            new DateOnly(2026, 1, 9), new DateOnly(2026, 1, 12)));
}
