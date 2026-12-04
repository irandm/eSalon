import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { pathToFileURL } from "node:url";
const { chromium } = await import(
  process.env.ESALON_PLAYWRIGHT_MODULE
    ? pathToFileURL(process.env.ESALON_PLAYWRIGHT_MODULE).href
    : "playwright"
);
const base = process.env.ESALON_TEST_URL || "http://127.0.0.1:3000";
assert.ok(
  ["127.0.0.1", "localhost"].includes(new URL(base).hostname),
  "UI fixtures must run against a local server",
);
await mkdir(".local/qa", { recursive: true });
const uid = (n) => `20000000-0000-0000-0000-${String(n).padStart(12, "0")}`;
const org = uid(2),
  userId = uid(1);
const now = new Date().toISOString();
const user = {
  id: userId,
  aud: "authenticated",
  role: "authenticated",
  email: "qa@example.test",
  email_confirmed_at: now,
  app_metadata: { provider: "email" },
  user_metadata: { full_name: "کاربر آزمایشی" },
  created_at: now,
};
const encoded = (x) => Buffer.from(JSON.stringify(x)).toString("base64url");
const token = `${encoded({ alg: "HS256", typ: "JWT" })}.${encoded({ sub: userId, aud: "authenticated", role: "authenticated", exp: Math.floor(Date.now() / 1000) + 3600 })}.test`;
const venue = {
  id: uid(3),
  organization_id: org,
  name: "سالن آزمایشی",
  address: "تهران",
  capacity: 120,
  price: 500000,
  facilities: ["پروژکتور"],
  images: [],
  active: true,
  created_at: now,
  updated_at: now,
};
const future = {
  id: uid(4),
  organization_id: org,
  venue_id: venue.id,
  title: "همایش آینده",
  description: "شرح برنامه",
  capacity: 20,
  starts_at: "2040-01-01T09:00:00Z",
  ends_at: "2040-01-01T12:00:00Z",
  status: "published",
  created_at: now,
};
const past = {
  ...future,
  id: uid(7),
  title: "همایش گذشته",
  starts_at: "2020-01-01T09:00:00Z",
  ends_at: "2020-01-01T12:00:00Z",
};
const type = {
  id: uid(5),
  organization_id: org,
  event_id: future.id,
  name: "ورود عمومی",
  kind: "free",
  price: 0,
  capacity: 20,
  created_at: now,
};
const ticket = {
  id: uid(6),
  organization_id: org,
  event_id: past.id,
  ticket_type_id: uid(8),
  customer_id: userId,
  payment_id: null,
  qr_token: uid(106),
  status: "issued",
  created_at: now,
};
let attendance = [];
let rentalRequest;
let purchaseKeys = [];
let denyPurchase = true;
const tables = {
  venues: [venue],
  events: [past, future],
  ticket_types: [{ ...type, id: uid(8), event_id: past.id }, type],
  tickets: [ticket],
  bookings: [],
  payments: [],
  venue_availability: [],
  venue_equipment: [
    {
      id: uid(9),
      venue_id: venue.id,
      organization_id: org,
      name: "میکروفون",
      category: "صوتی",
      quantity: 2,
      unit_price: 50000,
      active: true,
      details: "",
      created_at: now,
    },
  ],
  booking_equipment: [],
  certificates: [],
  organizations: [{ id: org, name: "سازمان آزمایشی" }],
  organization_members: [
    { organization_id: org, user_id: userId, role: "venue_owner" },
  ],
  users: [
    {
      id: userId,
      full_name: "کاربر آزمایشی",
      email: user.email,
      is_super_admin: false,
    },
  ],
};
const browser = await chromium.launch({
  headless: true,
  ...(process.env.ESALON_CHROME_PATH
    ? { executablePath: process.env.ESALON_CHROME_PATH }
    : {}),
});
const errors = [];
const unexpected = [];
const requests = [];
try {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    serviceWorkers: "block",
  });
  // All external traffic is intercepted; no account or database is changed.
  await context.route("**/*", async (route) => {
    const request = route.request(),
      url = new URL(request.url());
    if (url.origin === new URL(base).origin) return route.continue();
    if (!url.hostname.endsWith(".supabase.co")) {
      unexpected.push(request.url());
      return route.abort();
    }
    requests.push(url.pathname);
    const json = (body, status = 200) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify(body),
      });
    if (url.pathname === "/auth/v1/token")
      return json({
        access_token: token,
        refresh_token: "fixture-refresh",
        expires_in: 3600,
        token_type: "bearer",
        user,
      });
    if (url.pathname === "/auth/v1/user") return json(user);
    if (url.pathname === "/auth/v1/logout") return json({});
    if (url.pathname === "/rest/v1/rpc/customer_venue_catalog")
      return json([venue]);
    if (url.pathname === "/rest/v1/rpc/refresh_order_expiry") return json(null);
    if (url.pathname === "/rest/v1/rpc/dashboard_metrics")
      return json({
        events: 2,
        bookings: 0,
        revenue: 0,
        attendance: attendance.length,
        issuedTickets: 1,
        series: Array(12).fill(0),
        seriesMonths: Array.from(
          { length: 12 },
          (_, i) => `2026-${String(i + 1).padStart(2, "0")}-01`,
        ),
      });
    if (url.pathname === "/rest/v1/rpc/create_venue_rental") {
      rentalRequest = request.postDataJSON();
      return json({
        bookingId: uid(11),
        status: "pending",
        totalAmount: 550000,
      });
    }
    if (url.pathname === "/rest/v1/rpc/purchase_tickets") {
      purchaseKeys.push(request.postDataJSON().p_idempotency_key);
      if (denyPurchase)
        return json({ code: "23P01", message: "Not enough tickets" }, 409);
      return json({
        status: "issued",
        tickets: [{ qr_token: ticket.qr_token }],
      });
    }
    if (url.pathname === "/rest/v1/rpc/check_in") {
      assert.equal(request.postDataJSON().token, ticket.qr_token);
      attendance = [
        {
          id: uid(10),
          organization_id: org,
          ticket_id: ticket.id,
          operator_id: userId,
          checked_in_at: now,
        },
      ];
      return json(uid(10));
    }
    const table = url.pathname.replace("/rest/v1/", "");
    if (table === "attendance") return json(attendance);
    if (tables[table])
      return json(
        request.headers().accept?.includes("vnd.pgrst.object")
          ? tables[table][0]
          : tables[table],
      );
    unexpected.push(url.pathname);
    return json({ message: "unhandled fixture" }, 500);
  });
  const page = await context.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.setDefaultTimeout(15000);
  await page.goto(base + "/customer/");
  await page
    .getByRole("link", { name: "ورود یا ثبت‌نام", exact: true })
    .waitFor();
  await page.goto(base + "/login/?next=customer");
  await page.getByLabel("ایمیل", { exact: true }).fill(user.email);
  await page.getByLabel("رمز عبور", { exact: true }).fill("Fixture-only-123");
  await page.getByRole("button", { name: "ورود به حساب", exact: true }).click();
  await page
    .getByRole("heading", { name: venue.name, exact: true })
    .waitFor()
    .catch(async (e) => {
      console.error(
        await page.locator("body").innerText(),
        errors,
        unexpected,
        requests,
      );
      await page.screenshot({ path: ".local/qa/failure.png", fullPage: true });
      throw e;
    });
  await page.screenshot({
    path: ".local/qa/customer-desktop.png",
    fullPage: true,
  });
  await page
    .getByRole("button", { name: "انتخاب سالن و تجهیزات", exact: true })
    .click();
  assert.equal(await page.getByLabel("اتصال به رویداد (اختیاری)").count(), 0);
  await page.getByLabel("شروع رزرو", { exact: true }).fill("2040-03-01T09:00");
  await page.getByLabel("پایان رزرو", { exact: true }).fill("2040-03-01T13:00");
  await page.getByLabel("تعداد میکروفون", { exact: true }).fill("1");
  await page.locator(".rental-submit-row button.primary").click();
  await page.getByText(/درخواست رزرو ثبت شد/).waitFor();
  assert.equal(rentalRequest.p_event_id, null);
  assert.equal(rentalRequest.p_equipment[0].quantity, 1);
  await page
    .getByRole("button", { name: "خرید و دریافت بلیت", exact: true })
    .click();
  await page.locator("tbody").getByText(past.title, { exact: true }).waitFor();
  await page.getByRole("button", { name: "ثبت سفارش", exact: true }).click();
  await page.getByText(/ظرفیت باقی‌مانده/).waitFor();
  // Retrying after a page reload must send the same pending order key.
  await page.reload();
  await page
    .getByRole("button", { name: "خرید و دریافت بلیت", exact: true })
    .click();
  denyPurchase = false;
  await page.getByRole("button", { name: "ثبت سفارش", exact: true }).click();
  await page.getByText(/بلیت صادر شد/).waitFor();
  assert.equal(purchaseKeys[0], purchaseKeys[1]);
  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
    true,
    "ticket page fits mobile",
  );
  await page
    .getByRole("button", { name: "نمایش و چاپ بلیت", exact: true })
    .click();
  const dialog = page.getByRole("dialog");
  await dialog.getByAltText("QR ورود به رویداد", { exact: true }).waitFor();
  await page.screenshot({
    path: ".local/qa/ticket-mobile.png",
    fullPage: true,
  });
  assert.equal(
    await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    true,
    "print dialog fits mobile",
  );
  await page.emulateMedia({ media: "print" });
  assert.equal(await page.locator("main.customer-shell").isVisible(), false);
  assert.equal(await dialog.isVisible(), true);
  await page.pdf({
    path: ".local/qa/ticket.pdf",
    format: "A4",
    printBackground: true,
  });
  await page.emulateMedia({ media: "screen" });
  await dialog.getByRole("button", { name: "بستن", exact: true }).click();
  await page
    .getByRole("button", { name: "سالن‌ها و رویدادها", exact: true })
    .click();
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
    true,
    "catalog fits mobile",
  );
  await page.screenshot({
    path: ".local/qa/customer-mobile.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(base + "/");
  await page.getByRole("button", { name: "حضور و غیاب", exact: true }).click();
  await page.getByLabel("کد QR بلیت", { exact: true }).fill(ticket.qr_token);
  await page.getByRole("button", { name: "ثبت ورود", exact: true }).click();
  await page.getByText("ورود با موفقیت ثبت شد.", { exact: true }).waitFor();
  await page.getByLabel("کد QR بلیت", { exact: true }).fill(ticket.qr_token);
  await page.getByRole("button", { name: "ثبت ورود", exact: true }).click();
  await page.getByText(/این بلیت قبلاً پذیرش شده/).waitFor();
  await page.screenshot({ path: ".local/qa/attendance.png", fullPage: true });
  assert.deepEqual(errors, []);
  assert.deepEqual(unexpected, []);
  console.log(
    "PASS: fixture login, customer rental, retry key after reload, past tickets, mobile layout, QR/print PDF, repeat check-in; no real network mutations.",
  );
} finally {
  await browser.close();
}
