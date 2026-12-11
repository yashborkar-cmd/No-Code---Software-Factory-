using Inventory.Api.Data;
using Inventory.Api.Models;
using Microsoft.AspNetCore.Mvc;

namespace Inventory.Api.Controllers;

[ApiController]
[Route("api/items")]
public class ItemsController : ControllerBase
{
    private readonly InventoryContext _db;

    public ItemsController(InventoryContext db)
    {
        _db = db;
    }

    [HttpGet]
    public IEnumerable<Item> GetItems()
    {
        return _db.Items.ToList();
    }

    [HttpGet("{id}")]
    public ActionResult<Item> GetItem(int id)
    {
        var item = _db.Items.Find(id);
        return item is null ? NotFound() : item;
    }

    [HttpPost]
    public ActionResult<Item> CreateItem(Item item)
    {
        _db.Items.Add(item);
        _db.SaveChanges();
        return CreatedAtAction(nameof(GetItem), new { id = item.Id }, item);
    }

    public static int ReorderQuantity(int stock, int minimum)
    {
        return stock >= minimum ? 0 : minimum * 2 - stock;
    }
}
