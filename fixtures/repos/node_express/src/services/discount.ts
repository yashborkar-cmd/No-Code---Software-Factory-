export interface Discount {
  code: string;
  percent: number;
}

export class DiscountService {
  private readonly codes: Map<string, Discount> = new Map();

  register(discount: Discount): void {
    this.codes.set(discount.code, discount);
  }

  applyDiscount(total: number, code: string): number {
    const discount = this.codes.get(code);
    if (!discount) {
      return total;
    }
    return total * (1 - discount.percent / 100);
  }
}

export function isValidCode(code: string): boolean {
  return /^[A-Z0-9]{4,12}$/.test(code);
}
