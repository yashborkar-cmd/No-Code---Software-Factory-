const { computeTotal } = require("../src/services/pricing");

test("computes the total with tax", () => {
  expect(computeTotal([{ price: 10, quantity: 2 }])).toBe(24);
});
