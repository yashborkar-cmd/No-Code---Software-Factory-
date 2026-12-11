const test = require("node:test");
const assert = require("node:assert");
const { daysRequested, overlaps } = require("../leave");

const d = (s) => new Date(`${s}T00:00:00Z`);

test("AC-1 days requested counts both ends", () => {
  assert.strictEqual(daysRequested(d("2026-01-05"), d("2026-01-09")), 5);
});

test("AC-1 end before start is rejected", () => {
  assert.throws(() => daysRequested(d("2026-01-09"), d("2026-01-05")));
});

test("AC-2 overlapping leaves are detected", () => {
  assert.strictEqual(overlaps([d("2026-01-05"), d("2026-01-09")], [d("2026-01-09"), d("2026-01-12")]), true);
});
