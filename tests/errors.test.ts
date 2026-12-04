import { test } from "node:test";
import assert from "node:assert/strict";
import { dataError } from "../lib/errors";

test("capacity, reservation expiry and gateway errors have actionable messages", () => {
  assert.match(
    dataError({ code: "23P01", message: "Not enough tickets" }),
    /ظرفیت/,
  );
  assert.match(
    dataError({ code: "22023", message: "Reservation expired" }),
    /مهلت/,
  );
  assert.match(
    dataError({ code: "22023", message: "Organization must keep one owner" }),
    /مالک/,
  );
  assert.equal(
    dataError({ code: "APP_ERROR", message: "درگاه آماده نیست." }),
    "درگاه آماده نیست.",
  );
  assert.match(dataError(new TypeError("Failed to fetch")), /دسترسی مرورگر/);
});
