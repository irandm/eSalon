import { test, after } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";
const env = {
  ZARINPAL_MERCHANT_ID: "test",
  ZARINPAL_SANDBOX: "true",
  SAMAN_TERMINAL_ID: "123",
  SAMAN_CONTRACT_CONFIRMED: "true",
};
globalThis.Deno = { env: { get: (key) => env[key] } };
const originalFetch = globalThis.fetch;
after(() => {
  globalThis.fetch = originalFetch;
  delete globalThis.Deno;
});
const source = await readFile(
  new URL("../supabase/functions/_shared/gateways.ts", import.meta.url),
  "utf8",
);
const js = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const { ZarinPalGateway, SamanGateway } = await import(
  `data:text/javascript;base64,${Buffer.from(js).toString("base64")}`
);
test("ZarinPal verification uses stored authority and rejects callback substitution", async () => {
  let calls = 0;
  globalThis.fetch = async (_url, options) => {
    calls++;
    assert.equal(JSON.parse(options.body).authority, "A1");
    assert.equal(JSON.parse(options.body).amount, 2500000);
    return Response.json({ data: { code: 100, ref_id: 12345 } });
  };
  const gateway = new ZarinPalGateway();
  const input = {
    amount: 2500000,
    providerReference: "A1",
    metadata: { authority: "A1", sandbox: "true" },
    callback: { Authority: "attacker" },
  };
  await assert.rejects(() => gateway.verify(input));
  assert.equal(calls, 0);
  assert.equal(
    (await gateway.verify({ ...input, callback: { Authority: "A1" } }))
      .verified,
    true,
  );
  globalThis.fetch = async () => Response.json({ data: { code: -21 } });
  assert.equal(
    (await gateway.verify({ ...input, callback: {} })).verified,
    false,
  );
});
test("SEP response must prove success, exact amount, terminal and reference", async () => {
  const gateway = new SamanGateway();
  const input = {
    amount: 10000,
    providerReference: "token",
    metadata: { transactionKey: "session", terminalId: "123" },
    callback: { RefNum: "reference" },
  };
  const valid = {
    Success: true,
    ResultCode: 0,
    TransactionDetail: {
      OrginalAmount: 10000,
      RefNum: "reference",
      TerminalNumber: 123,
    },
  };
  for (const patch of [
    { Success: false },
    { ResultCode: 1 },
    { TransactionDetail: { ...valid.TransactionDetail, OrginalAmount: 9999 } },
    { TransactionDetail: { ...valid.TransactionDetail, RefNum: "another" } },
    { TransactionDetail: { ...valid.TransactionDetail, TerminalNumber: 999 } },
  ]) {
    globalThis.fetch = async () => Response.json({ ...valid, ...patch });
    assert.equal((await gateway.verify(input)).verified, false);
  }
  globalThis.fetch = async () => Response.json(valid);
  assert.equal((await gateway.verify(input)).verified, true);
  globalThis.fetch = async () => Response.json(10000);
  assert.equal((await gateway.verify(input)).verified, false);
  delete env.SAMAN_CONTRACT_CONFIRMED;
  assert.throws(() => new SamanGateway());
});

test("verification rejects unsafe amounts, missing bank receipts and sandbox crossover", async () => {
  let calls = 0;
  globalThis.fetch = async () => {
    calls++;
    return Response.json({ data: { code: 100 } });
  };
  const gateway = new ZarinPalGateway();
  const input = {
    amount: 10000,
    providerReference: "A1",
    metadata: { authority: "A1", sandbox: "true" },
    callback: {},
  };
  for (const amount of [0, -1, NaN, 1.5, Number.MAX_SAFE_INTEGER + 1])
    await assert.rejects(() => gateway.verify({ ...input, amount }));
  await assert.rejects(() =>
    gateway.verify({
      ...input,
      metadata: { authority: "A1", sandbox: "false" },
    }),
  );
  assert.equal(calls, 0);
  assert.equal((await gateway.verify(input)).verified, false);
  globalThis.fetch = async () =>
    Response.json({ data: { code: 100, ref_id: 123 } }, { status: 500 });
  assert.equal((await gateway.verify(input)).verified, false);
});
