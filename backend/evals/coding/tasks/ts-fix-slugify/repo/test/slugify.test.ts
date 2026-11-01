import { strictEqual } from "node:assert";
import { test } from "node:test";
import { slugify } from "../src/slugify.ts";

test("one hyphen for a run of separators", () => {
  strictEqual(slugify("Hello,   World"), "hello-world");
});

test("no hyphen at the ends", () => {
  strictEqual(slugify("  Hello!  "), "hello");
});
