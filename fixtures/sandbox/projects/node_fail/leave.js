function daysRequested(start, end) {
  if (end < start) throw new Error("end before start");
  return Math.round((end - start) / 86400000) + 1;
}

function overlaps(a, b) {
  return a[0] < b[1] && b[0] < a[1]; // bug: touching ranges
}

module.exports = { daysRequested, overlaps };
