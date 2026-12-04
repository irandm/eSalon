import { test, after } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";

// Exercise the real request handlers with isolated Auth/PostgREST and gateway
// doubles. These tests never send network traffic or claim a live bank payment.
const handlers = {};
let currentHandler;
let state;
const env = {
  SUPABASE_URL: "https://example.supabase.co",
  SUPABASE_ANON_KEY: "public",
  SUPABASE_SERVICE_ROLE_KEY: "service",
  PUBLIC_APP_URL: "http://127.0.0.1:3000/customer/",
};
globalThis.Deno = {
  env: { get: (key) => env[key] },
  serve: (handler) => {
    handlers[currentHandler] = handler;
  },
};
globalThis.__edgeMocks = {
  createClient(_url, key) {
    const service = key === "service";
    return {
      auth: {
        getUser: async () => ({
          data: { user: state.authenticated ? { id: "user" } : null },
          error: null,
        }),
      },
      from() {
        const filters = [];
        let patch;
        const query = {
          select() {
            return query;
          },
          eq(key, value) {
            filters.push([key, value]);
            return query;
          },
          update(value) {
            patch = value;
            return query;
          },
          single() {
            return execute();
          },
          then(resolve, reject) {
            return execute().then(resolve, reject);
          },
        };
        async function execute() {
          const allowed = service || state.allowed;
          const match =
            allowed &&
            filters.every(([key, value]) => state.payment[key] === value);
          if (!match) return { data: null, error: { message: "not found" } };
          if (patch) {
            assert.ok(service);
            state.updates.push(structuredClone(patch));
            Object.assign(state.payment, patch);
          }
          return { data: structuredClone(state.payment), error: null };
        }
        return query;
      },
      async rpc(name, args) {
        assert.ok(service);
        if (name === "claim_payment_checkout") {
          const claimed =
            !state.payment.checkout_started_at &&
            state.payment.status === "pending";
          if (claimed) state.payment.checkout_started_at = "started";
          return { data: claimed, error: null };
        }
        assert.equal(name, "verify_payment_webhook");
        state.verifications++;
        assert.equal(args.p_amount, state.payment.amount);
        if (state.failCommit)
          return { error: { message: "DB temporarily unavailable" } };
        state.payment.status = "verified";
        state.payment.provider_reference = args.p_provider_reference;
        return { data: { status: "verified" }, error: null };
      },
    };
  },
  assertZarinPalEnvironment() {},
  gateway() {
    return {
      async create() {
        state.creates++;
        if (state.createFails) throw new Error("network timeout");
        return {
          providerReference: "authority",
          metadata: { authority: "authority", sandbox: "true" },
          redirect: {
            method: "GET",
            action: "https://sandbox.zarinpal.com/pg/StartPay/authority",
          },
        };
      },
      async verify() {
        state.checks++;
        return {
          verified: state.bankVerified,
          providerReference: "verified-ref",
          message: "unverified",
        };
      },
    };
  },
};
for (const name of ["payment-create", "payment-callback", "payment-status"]) {
  currentHandler = name;
  const source = (
    await readFile(
      new URL(`../supabase/functions/${name}/index.ts`, import.meta.url),
      "utf8",
    )
  )
    .replace(
      /import\s*\{[^}]*\}\s*from\s*["']npm:@supabase\/supabase-js@2["'];?/,
      "const {createClient}=globalThis.__edgeMocks;",
    )
    .replace(
      /import\s*\{[^}]*\}\s*from\s*["']\.\.\/_shared\/gateways.ts["'];?/,
      'const {gateway,assertZarinPalEnvironment}=globalThis.__edgeMocks; type GatewayName="zarinpal"|"saman";',
    );
  const js = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;
  await import(
    `data:text/javascript;base64,${Buffer.from(js).toString("base64")}`
  );
}
after(() => {
  delete globalThis.Deno;
  delete globalThis.__edgeMocks;
});
function reset(provider = "saman") {
  state = {
    authenticated: true,
    allowed: true,
    creates: 0,
    checks: 0,
    verifications: 0,
    updates: [],
    bankVerified: false,
    payment: {
      id: "payment",
      customer_id: "user",
      amount: 10000,
      status: "pending",
      provider,
      provider_reference: "token",
      metadata: {
        token: "token",
        transactionKey: "session",
        terminalId: "123",
        orderId: "payment",
      },
    },
  };
}
const callback = (values) =>
  handlers["payment-callback"](
    new Request(
      "https://example.supabase.co/functions/v1/payment-callback?payment_id=payment&gateway=saman",
      {
        method: "POST",
        body: new URLSearchParams({
          RefNum: "candidate-ref",
          ResNum: "payment",
          Token: "token",
          TerminalId: "123",
          ...values,
        }),
      },
    ),
  );
const post = (name, body, auth = true) =>
  handlers[name](
    new Request("https://example.supabase.co/functions/v1/" + name, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(auth ? { Authorization: "Bearer user-session" } : {}),
      },
      body: JSON.stringify(body),
    }),
  );

test("forged SEP callback never writes references or verifies an order", async () => {
  reset();
  await callback({ ResNum: "foreign-order" });
  assert.equal(state.checks, 0);
  assert.equal(state.verifications, 0);
  assert.deepEqual(state.updates, []);
  await callback({}); // Binding is correct, but the bank denies verification.
  assert.equal(state.checks, 1);
  assert.equal(state.verifications, 0);
  assert.deepEqual(state.updates, []);
  assert.equal(state.payment.metadata.refNum, undefined);
});
test("verified callback saves trusted reference and repeated callback is idempotent", async () => {
  reset();
  state.bankVerified = true;
  await callback({});
  await callback({});
  assert.equal(state.checks, 1);
  assert.equal(state.verifications, 1);
  assert.equal(state.payment.status, "verified");
  assert.equal(state.payment.metadata.refNum, "verified-ref");
});
test("status reconciles a verified bank result after a DB commit failure", async () => {
  reset();
  state.bankVerified = true;
  state.failCommit = true;
  await callback({});
  assert.equal(state.payment.status, "pending");
  assert.equal(state.payment.metadata.refNum, "verified-ref");
  state.failCommit = false;
  const response = await post("payment-status", { paymentId: "payment" });
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "verified");
});
test("checkout and status require validated auth and RLS-visible payment", async () => {
  for (const name of ["payment-create", "payment-status"]) {
    reset();
    const body = { paymentId: "payment", gateway: "saman" };
    assert.equal((await post(name, body, false)).status, 401);
    state.authenticated = false;
    assert.equal((await post(name, body)).status, 401);
    state.authenticated = true;
    state.allowed = false;
    assert.equal((await post(name, body)).status, 404);
    assert.equal(state.creates + state.checks + state.verifications, 0);
  }
});
test("two checkout requests claim an order once and keep an ambiguous start held", async () => {
  reset("pending_gateway");
  state.payment.provider_reference = null;
  state.payment.metadata = {};
  const body = { paymentId: "payment", gateway: "zarinpal" };
  const responses = await Promise.all([
    post("payment-create", body),
    post("payment-create", body),
  ]);
  assert.deepEqual(responses.map((r) => r.status).sort(), [200, 409]);
  assert.equal(state.creates, 1);
  reset("pending_gateway");
  state.payment.provider_reference = null;
  state.payment.metadata = {};
  state.createFails = true;
  assert.equal((await post("payment-create", body)).status, 400);
  assert.equal((await post("payment-create", body)).status, 409);
  assert.equal(state.creates, 1);
  assert.ok(state.payment.checkout_started_at);
});
test("closed orders cannot reach an adapter or acquire a second checkout", async () => {
  reset();
  state.payment.status = "failed";
  state.bankVerified = true;
  await callback({});
  assert.equal(state.checks, 0);
  assert.equal(
    (await post("payment-create", { paymentId: "payment", gateway: "saman" }))
      .status,
    409,
  );
  assert.equal(state.verifications, 0);
  assert.equal(state.creates, 0);
});
