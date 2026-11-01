import { strictEqual } from "node:assert";
import { test } from "node:test";
import { total } from "../src/cart.ts";
import { discountFor } from "../src/pricing.ts";

const items = [{ price: 10, quantity: 2 }, { price: 5, quantity: 1 }];

test("the known codes", () => {
  strictEqual(discountFor("SAVE10"), 0.1);
  strictEqual(discountFor("SAVE25"), 0.25);
});

test("an unknown code is worth nothing", () => {
  strictEqual(discountFor("NOPE"), 0);
  strictEqual(total(items, "NOPE"), 25);
});

test("a code comes off the total", () => {
  strictEqual(total(items, "SAVE10"), 22.5);
  strictEqual(total(items, "SAVE25"), 18.75);
});

test("no code changes nothing", () => {
  strictEqual(total(items), 25);
});

test("rounded to two places", () => {
  strictEqual(total([{ price: 3.33, quantity: 1 }], "SAVE25"), 2.5);
});
