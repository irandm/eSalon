import { test } from "node:test";
import assert from "node:assert/strict";
import { collectPages } from "../lib/repository";
test("list retrieval crosses a PostgREST page boundary without truncation", async () => {
  const calls: number[][] = [];
  const rows = await collectPages(async (from, to) => {
    calls.push([from, to]);
    return {
      data: Array.from({ length: from === 0 ? 500 : 3 }, (_, i) => ({
        id: from + i,
      })),
      error: null,
    };
  });
  assert.equal(rows.length, 503);
  assert.equal(rows[502].id, 502);
  assert.deepEqual(calls, [
    [0, 499],
    [500, 999],
  ]);
});
test("later page failure rejects the result instead of returning incomplete data", async () => {
  await assert.rejects(
    () =>
      collectPages(async (from) =>
        from
          ? { data: null, error: new Error("offline") }
          : { data: Array(500).fill({ id: 1 }), error: null },
      ),
    /offline/,
  );
});
