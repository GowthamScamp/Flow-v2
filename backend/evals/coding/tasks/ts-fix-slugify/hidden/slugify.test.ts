import { strictEqual } from "node:assert";
import { test } from "node:test";
import { slugify } from "../src/slugify.ts";

test("digits stay", () => {
  strictEqual(slugify("Top 10 Tips"), "top-10-tips");
});

test("only separators gives nothing", () => {
  strictEqual(slugify("!!!"), "");
});

test("already clean", () => {
  strictEqual(slugify("plain"), "plain");
});
