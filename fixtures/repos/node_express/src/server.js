const express = require("express");
const orders = require("./routes/orders");

const app = express();
app.use(express.json());

app.get("/health", (req, res) => res.json({ status: "ok" }));
app.use("/orders", orders);

function start(port) {
  return app.listen(port, () => console.log(`listening on ${port}`));
}

if (require.main === module) {
  start(process.env.PORT || 3000);
}

module.exports = { app, start };
