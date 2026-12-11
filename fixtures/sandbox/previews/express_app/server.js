// Sample Express app for M02 preview and smoke tests.
const express = require("express");

const app = express();
app.use(express.json());
let nextId = 1;
const leaves = new Map();

app.get("/health", (req, res) => res.json({ status: "ok" }));

app.post("/leaves", (req, res) => {
  const { employee, days } = req.body || {};
  if (typeof employee !== "string" || !Number.isInteger(days)) {
    return res.status(422).json({ error: "employee and days are required" });
  }
  const leave = { id: nextId++, employee, days };
  leaves.set(leave.id, leave);
  return res.status(201).json(leave);
});

app.get("/leaves/:id", (req, res) => {
  const leave = leaves.get(Number(req.params.id));
  return leave ? res.json(leave) : res.status(404).json({ error: "not found" });
});

app.get("/leaves", (req, res) => res.json([...leaves.values()]));

const port = Number(process.env.PORT || 3000);
app.listen(port, "0.0.0.0", () => console.log(`listening on ${port}`));
