// Clean sample: none of these may be flagged.
const path = require("path");
const token = process.env.TOKEN;
const evaluate = (x) => x * 2;
app.get("/health", (req, res) => res.json({ ok: true, file: path.join(__dirname, "a") }));
module.exports = { token, evaluate };
