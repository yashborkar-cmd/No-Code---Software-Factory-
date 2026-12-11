using Inventory.Api.Controllers;
using Xunit;

public class ReorderTests
{
    [Fact]
    public void ReordersWhenBelowMinimum()
    {
        Assert.Equal(15, ItemsController.ReorderQuantity(5, 10));
    }
}
