using System.ComponentModel.DataAnnotations;

namespace Inventory.Api.Models;

public class Item
{
    [Key]
    public int Id { get; set; }

    [Required]
    public string Name { get; set; } = "";

    public int Stock { get; set; }

    public int WarehouseId { get; set; }

    public Warehouse? Warehouse { get; set; }
}

public class Warehouse
{
    public int Id { get; set; }

    [Required]
    public string City { get; set; } = "";
}
