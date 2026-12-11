using Inventory.Api.Models;
using Microsoft.EntityFrameworkCore;

namespace Inventory.Api.Data;

public class InventoryContext : DbContext
{
    public DbSet<Item> Items { get; set; } = null!;
    public DbSet<Warehouse> Warehouses { get; set; } = null!;
}
