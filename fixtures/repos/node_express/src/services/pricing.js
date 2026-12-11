const TAX_RATE = 0.2;

function computeTotal(items) {
  const subtotal = items.reduce((sum, item) => sum + item.price * item.quantity, 0);
  return Math.round(subtotal * (1 + TAX_RATE) * 100) / 100;
}

const formatPrice = (amount) => `$${amount.toFixed(2)}`;

module.exports = { computeTotal, formatPrice };
