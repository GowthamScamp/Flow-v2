import { strictEqual } from "node:assert";
import { test } from "node:test";
import { total } from "../src/cart.ts";

test("adds the lines", () => {
  strictEqual(total([{ price: 2, quantity: 3 }, { price: 1, quantity: 1 }]), 7);
});
