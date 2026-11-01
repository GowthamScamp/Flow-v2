export function lineTotal(price: number, quantity: number): number {
  return price * quantity;
}

export function discountFor(code: string): number {
  if (code === "SAVE10") return 0.1;
  if (code === "SAVE25") return 0.25;
  return 0;
}
