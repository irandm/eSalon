import { test } from "node:test";
import assert from "node:assert/strict";
import { csvText } from "../lib/csv";
test("CSV preserves Persian, commas and quotes and prevents spreadsheet formulas", () => {
  const value = csvText([["سلام، دوست", 'a,"b"', '=HYPERLINK("bad")', 1000]]);
  assert.ok(value.startsWith('\ufeff"سلام، دوست"'));
  assert.ok(value.includes('"a,""b"""'));
  assert.ok(value.includes("\"'=HYPERLINK"));
});
