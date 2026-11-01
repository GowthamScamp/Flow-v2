import { discountFor, lineTotal } from "./pricing.ts";

export interface Item {
  price: number;
  quantity: number;
}

export function total(items: Item[], code?: string): number {
  const sum = items.reduce((sum, item) => sum + lineTotal(item.price, item.quantity), 0);
  if (code === undefined) return sum;
  return Math.round(sum * (1 - discountFor(code)) * 100) / 100;
}
