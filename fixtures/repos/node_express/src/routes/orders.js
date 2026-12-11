const express = require("express");
const { computeTotal } = require("../services/pricing");

const router = express.Router();
const orders = new Map();

router.get("/", (req, res) => res.json([...orders.values()]));

router.get("/:id", (req, res) => {
  const order = orders.get(Number(req.params.id));
  if (!order) return res.status(404).json({ error: "not found" });
  return res.json(order);
});

router.post("/", (req, res) => {
  const id = orders.size + 1;
  const order = { id, items: req.body.items, total: computeTotal(req.body.items) };
  orders.set(id, order);
  res.status(201).json(order);
});

module.exports = router;
