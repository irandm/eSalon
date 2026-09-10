import { test } from "node:test";
import assert from "node:assert/strict";
import { venueSchema, authSchema, overlaps } from "../lib/validation";
const venue = {
  name: "سالن آفتاب",
  address: "تهران، ولیعصر",
  capacity: 100,
  price: 2000000,
  facilities: ["اینترنت"],
  images: [],
  active: true,
};
test("venue validation rejects invalid money, capacity and unsafe image schemes", () => {
  assert.equal(venueSchema.safeParse(venue).success, true);
  for (const patch of [
    { price: -1 },
    { capacity: 0 },
    { capacity: 1.5 },
    { images: ["javascript:alert(1)"] },
    { images: ["http://example.com/a.png"] },
    { name: " " },
  ])
    assert.equal(venueSchema.safeParse({ ...venue, ...patch }).success, false);
});
test("password auth requires a valid email and at least eight characters", () => {
  assert.equal(
    authSchema.safeParse({ email: "test@example.com", password: "long-enough" })
      .success,
    true,
  );
  assert.equal(
    authSchema.safeParse({ email: "not-an-email", password: "long-enough" })
      .success,
    false,
  );
  assert.equal(
    authSchema.safeParse({ email: "test@example.com", password: "short" })
      .success,
    false,
  );
});
test("half-open booking intervals allow adjacency and reject containment and overlap", () => {
  assert.equal(
    overlaps(
      "2026-09-10T09:00:00Z",
      "2026-09-10T10:00:00Z",
      "2026-09-10T10:00:00Z",
      "2026-09-10T11:00:00Z",
    ),
    false,
  );
  assert.equal(
    overlaps(
      "2026-09-10T09:00:00Z",
      "2026-09-10T11:00:00Z",
      "2026-09-10T10:00:00Z",
      "2026-09-10T12:00:00Z",
    ),
    true,
  );
  assert.equal(
    overlaps(
      "2026-09-10T09:00:00Z",
      "2026-09-10T14:00:00Z",
      "2026-09-10T10:00:00Z",
      "2026-09-10T12:00:00Z",
    ),
    true,
  );
});
