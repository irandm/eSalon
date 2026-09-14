import { before, after, test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { PGlite } from "@electric-sql/pglite";
import { btree_gist } from "@electric-sql/pglite/contrib/btree_gist";

// Real PostgreSQL engine in WASM. Only the Supabase auth schema/JWT helper is
// emulated; application migrations, constraints, roles and RLS execute unchanged.
const db = new PGlite({ extensions: { btree_gist } });
const id = (n) => `00000000-0000-0000-0000-${String(n).padStart(12, "0")}`;
const ownerA = id(1),
  ownerB = id(2),
  manager = id(3),
  operator = id(4),
  customer = id(5),
  oldUser = id(6);
let orgA, orgB, venueA, venueB;
async function asUser(user) {
  await db.exec("reset role;set role authenticated;");
  await db.query("select set_config('request.jwt.claim.sub',$1,false)", [user]);
}
async function admin() {
  await db.exec("reset role;");
  await db.exec("select set_config('request.jwt.claim.sub','',false);");
}
const denied = async (operation, code = "42501") =>
  assert.rejects(operation, (e) => e.code === code);
before(async () => {
  await db.exec(`create role anon;create role authenticated;create role service_role bypassrls;
 create schema auth;create table auth.users(id uuid primary key,email text,raw_user_meta_data jsonb default '{}');
 create function auth.uid() returns uuid language sql stable as $$select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid$$;
 grant usage on schema auth,public to anon,authenticated,service_role;
 grant execute on function auth.uid() to anon,authenticated,service_role;`);
  await db.query("insert into auth.users(id) values($1)", [oldUser]);
  await db.exec(
    await readFile(
      new URL("../supabase/migrations/0001_initial.sql", import.meta.url),
      "utf8",
    ),
  );
  // Exercise hardening against Supabase-style inherited default privileges.
  await db.exec("grant all on all tables in schema public to authenticated;");
  const repairMigration = await readFile(
    new URL("../supabase/migrations/0002_repair.sql", import.meta.url),
    "utf8",
  );
  await db.exec(repairMigration);
  // The repair migration must also be safe when the original migration (or a
  // previous repair attempt) already created part of its objects.
  await db.exec(repairMigration);
  await db.exec(
    await readFile(
      new URL("../supabase/migrations/0003_event_ticketing.sql", import.meta.url),
      "utf8",
    ),
  );
  await db.exec(
    await readFile(
      new URL("../supabase/migrations/0004_venue_rentals.sql", import.meta.url),
      "utf8",
    ),
  );
  await db.exec(
    await readFile(
      new URL("../supabase/migrations/0005_payment_checkout.sql", import.meta.url),
      "utf8",
    ),
  );
  await db.exec(
    await readFile(
      new URL("../supabase/migrations/0006_team_management.sql", import.meta.url),
      "utf8",
    ),
  );
  for (const user of [ownerA, ownerB, manager, operator, customer])
    await db.query("insert into auth.users(id) values($1)", [user]);
  await asUser(ownerA);
  orgA = (await db.query("select public.create_organization('سازمان الف') id"))
    .rows[0].id;
  await asUser(ownerB);
  orgB = (await db.query("select public.create_organization('سازمان ب') id"))
    .rows[0].id;
  await admin();
  for (const [user, role] of [
    [manager, "event_manager"],
    [operator, "checkin_operator"],
    [customer, "customer"],
  ])
    await db.query("insert into public.organization_members values($1,$2,$3)", [
      orgA,
      user,
      role,
    ]);
  await asUser(ownerA);
  venueA = (
    await db.query(
      "insert into public.venues(organization_id,name,capacity) values($1,'سالن الف',100) returning id",
      [orgA],
    )
  ).rows[0].id;
  await asUser(ownerB);
  venueB = (
    await db.query(
      "insert into public.venues(organization_id,name,capacity) values($1,'سالن ب',100) returning id",
      [orgB],
    )
  ).rows[0].id;
});
after(async () => {
  await db.close();
});

test("migration backfills existing auth users; tenant tables forbid TRUNCATE", async () => {
  await admin();
  assert.equal(
    (
      await db.query("select count(*)::int n from public.users where id=$1", [
        oldUser,
      ])
    ).rows[0].n,
    1,
  );
  const privileges = await db.query(
    "select c.relname from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relkind='r' and has_table_privilege('authenticated',c.oid,'TRUNCATE')",
  );
  assert.equal(privileges.rows.length, 0);
});
test("owners read only their organization and cannot forge tenant IDs", async () => {
  await asUser(ownerA);
  assert.deepEqual(
    (await db.query("select id from public.venues")).rows.map((r) => r.id),
    [venueA],
  );
  assert.equal(
    (
      await db.query(
        "update public.venues set name='forged' where id=$1 returning id",
        [venueB],
      )
    ).rows.length,
    0,
  );
  assert.equal(
    (
      await db.query("delete from public.venues where id=$1 returning id", [
        venueB,
      ])
    ).rows.length,
    0,
  );
  await denied(() =>
    db.query(
      "insert into public.venues(organization_id,name,capacity) values($1,'forged',50)",
      [orgB],
    ),
  );
  await denied(() =>
    db.query("update public.venues set organization_id=$1 where id=$2", [
      orgB,
      venueA,
    ]),
  );
});
test("owner create/update/delete persist and optimistic timestamp changes", async () => {
  await asUser(ownerA);
  const first = (
    await db.query(
      "insert into public.venues(organization_id,name,capacity) values($1,'سالن جدید',30) returning *",
      [orgA],
    )
  ).rows[0];
  const updated = (
    await db.query(
      "update public.venues set name='نام جدید' where id=$1 returning *",
      [first.id],
    )
  ).rows[0];
  assert.equal(updated.name, "نام جدید");
  assert.notEqual(updated.updated_at, first.updated_at);
  await asUser(ownerB);
  assert.equal(
    (await db.query("select * from public.venues where id=$1", [first.id])).rows
      .length,
    0,
  );
  await asUser(ownerA);
  assert.equal(
    (
      await db.query("delete from public.venues where id=$1 returning id", [
        first.id,
      ])
    ).rows.length,
    1,
  );
  assert.equal(
    (await db.query("select * from public.venues where id=$1", [first.id])).rows
      .length,
    0,
  );
});
test("manager/operator/customer cannot write venues or elevate privileges", async () => {
  for (const user of [manager, operator, customer]) {
    await asUser(user);
    await denied(() =>
      db.query(
        "insert into public.venues(organization_id,name,capacity) values($1,'غیرمجاز',50)",
        [orgA],
      ),
    );
  }
  await asUser(ownerA);
  await denied(() =>
    db.query("update public.users set is_super_admin=true where id=$1", [
      ownerA,
    ]),
  );
  await denied(() =>
    db.query(
      "update public.organization_members set role='venue_owner' where user_id=$1",
      [customer],
    ),
  );
  await denied(() =>
    db.query(
      "insert into public.payments(organization_id,customer_id,amount,provider,idempotency_key) values($1,$2,100,'fake',gen_random_uuid())",
      [orgA, ownerA],
    ),
  );
});
test("cross-tenant availability fails consistently before schedule lookup", async () => {
  await asUser(ownerA);
  const spoof = () =>
    db.query(
      "insert into public.venue_availability(organization_id,venue_id,starts_at,ends_at) values($1,$2,'2030-01-01 09:00Z','2030-01-01 10:00Z')",
      [orgA, venueB],
    );
  await denied(spoof);
  await admin();
  await db.query(
    "insert into public.bookings(organization_id,venue_id,customer_id,starts_at,ends_at) values($1,$2,$3,'2030-01-01 09:00Z','2030-01-01 10:00Z')",
    [orgB, venueB, ownerB],
  );
  await asUser(ownerA);
  await denied(spoof);
});
test("booking and availability exclude overlap, allow adjacency, protect history", async () => {
  await asUser(ownerA);
  const block = (
    await db.query(
      "insert into public.venue_availability(organization_id,venue_id,starts_at,ends_at) values($1,$2,'2030-02-01 09:00Z','2030-02-01 10:00Z') returning id",
      [orgA, venueA],
    )
  ).rows[0].id;
  await denied(
    () =>
      db.query(
        "insert into public.venue_availability(organization_id,venue_id,starts_at,ends_at) values($1,$2,'2030-02-01 09:30Z','2030-02-01 11:00Z')",
        [orgA, venueA],
      ),
    "23P01",
  );
  await admin();
  await denied(
    () =>
      db.query(
        "insert into public.bookings(organization_id,venue_id,customer_id,starts_at,ends_at) values($1,$2,$3,'2030-02-01 09:30Z','2030-02-01 11:00Z')",
        [orgA, venueA, ownerA],
      ),
    "23P01",
  );
  await db.query(
    "insert into public.bookings(organization_id,venue_id,customer_id,starts_at,ends_at) values($1,$2,$3,'2030-02-01 10:00Z','2030-02-01 11:00Z')",
    [orgA, venueA, ownerA],
  );
  await denied(
    () =>
      db.query(
        "insert into public.bookings(organization_id,venue_id,customer_id,starts_at,ends_at) values($1,$2,$3,'2030-02-01 10:30Z','2030-02-01 12:00Z')",
        [orgA, venueA, ownerA],
      ),
    "23P01",
  );
  await asUser(ownerA);
  await denied(
    () => db.query("delete from public.venues where id=$1", [venueA]),
    "23503",
  );
  await db.query("delete from public.venue_availability where id=$1", [block]);
});
test("event ticketing enforces capacity, issues free tickets and makes check-in idempotent", async () => {
  await asUser(ownerA);
  const event = (
    await db.query(
      "insert into public.events(organization_id,venue_id,title,starts_at,ends_at,capacity,status) values($1,$2,'رویداد آزمایشی','2031-04-01 09:00Z','2031-04-01 12:00Z',3,'published') returning id",
      [orgA, venueA],
    )
  ).rows[0].id;
  const freeType = (
    await db.query(
      "select public.create_ticket_type($1,'رایگان','free',0,2) id",
      [event],
    )
  ).rows[0].id;
  await asUser(customer);
  const order = (
    await db.query(
      "select public.purchase_tickets($1,$2,1,gen_random_uuid()) order_data",
      [event, freeType],
    )
  ).rows[0].order_data;
  assert.equal(order.status, "issued");
  const ticket = (
    await db.query("select id,qr_token,status from public.tickets where event_id=$1", [event])
  ).rows[0];
  assert.equal(ticket.status, "issued");
  await asUser(operator);
  const firstCheckIn = (
    await db.query("select public.check_in($1) id", [ticket.qr_token])
  ).rows[0].id;
  const secondCheckIn = (
    await db.query("select public.check_in($1) id", [ticket.qr_token])
  ).rows[0].id;
  assert.equal(secondCheckIn, firstCheckIn);
  await asUser(customer);
  await denied(
    () => db.query("select public.purchase_tickets($1,$2,2,gen_random_uuid())", [event, freeType]),
    "23P01",
  );
  await asUser(ownerA);
  const paidType = (
    await db.query(
      "select public.create_ticket_type($1,'ویژه','vip',250000,1) id",
      [event],
    )
  ).rows[0].id;
  await asUser(customer);
  const paidOrder = (
    await db.query(
      "select public.purchase_tickets($1,$2,1,gen_random_uuid()) order_data",
      [event, paidType],
    )
  ).rows[0].order_data;
  assert.equal(paidOrder.status, "awaiting_payment");
  assert.equal(
    (await db.query("select status from public.tickets where ticket_type_id=$1", [paidType])).rows[0].status,
    "reserved",
  );
});
test("venue rentals allocate equipment atomically and isolate customer bookings", async () => {
  await asUser(ownerA);
  const equipment = (
    await db.query(
      "select public.save_venue_equipment(null,$1,'پروژکتور','تصویری',2,150000,'Full HD',true) id",
      [venueA],
    )
  ).rows[0].id;
  await asUser(customer);
  const rental = (
    await db.query(
      "select public.create_venue_rental($1,null,'2032-06-01 09:00Z','2032-06-01 13:00Z','رزرو کامل سالن',$2::jsonb) data",
      [venueA, JSON.stringify([{ equipment_id: equipment, quantity: 2 }])],
    )
  ).rows[0].data;
  assert.equal(rental.status, "pending");
  assert.equal(rental.totalAmount, 300000);
  const bookingId = rental.bookingId;
  assert.equal(
    (await db.query("select quantity from public.booking_equipment where booking_id=$1", [bookingId])).rows[0].quantity,
    2,
  );
  await denied(
    () =>
      db.query(
        "select public.create_venue_rental($1,null,'2032-06-01 10:00Z','2032-06-01 11:00Z','تداخل',$2::jsonb)",
        [venueA, JSON.stringify([{ equipment_id: equipment, quantity: 1 }])],
      ),
    "23P01",
  );
  await asUser(ownerA);
  assert.equal(
    (await db.query("select count(*)::int n from public.booking_equipment where booking_id=$1", [bookingId])).rows[0].n,
    1,
  );
  await db.query("select public.change_booking_status($1,'confirmed')", [bookingId]);
  await asUser(customer);
  await db.query("select public.change_booking_status($1,'cancelled')", [bookingId]);
  await asUser(ownerB);
  assert.equal((await db.query("select * from public.bookings where id=$1", [bookingId])).rows.length, 0);
});
test("booking payment intents are idempotent and trusted verification checks amount", async () => {
  await asUser(ownerA);
  await db.query("update public.venues set price=500000 where id=$1", [venueA]);
  await asUser(customer);
  const rental = (
    await db.query(
      "select public.create_venue_rental($1,null,'2033-06-01 09:00Z','2033-06-01 13:00Z','پرداخت رزرو','[]'::jsonb) data",
      [venueA],
    )
  ).rows[0].data;
  const bookingId = rental.bookingId;
  const first = (
    await db.query("select public.create_booking_payment($1,'zarinpal') data", [bookingId])
  ).rows[0].data;
  const second = (
    await db.query("select public.create_booking_payment($1,'saman') data", [bookingId])
  ).rows[0].data;
  assert.equal(first.paymentId, second.paymentId);
  assert.equal(first.amount, 5000000);
  await admin();
  await denied(
    () => db.query("select public.verify_payment_webhook($1,'REF-1',$2)", [first.paymentId, 4999999]),
    "22023",
  );
  const verified = (
    await db.query("select public.verify_payment_webhook($1,'REF-1',$2) data", [first.paymentId, 5000000])
  ).rows[0].data;
  assert.equal(verified.status, "verified");
  await asUser(customer);
  assert.equal(
    (await db.query("select status,provider from public.payments where id=$1", [first.paymentId])).rows[0].status,
    "verified",
  );
});
test("organization owners manage members without losing the last owner", async () => {
  await admin();
  await db.query("update auth.users set email=$1 where id=$2", ["manager@esalon.test", manager]);
  await asUser(ownerA);
  await db.query("select public.add_organization_member($1,'manager@esalon.test','checkin_operator')", [orgA]);
  assert.equal(
    (await db.query("select role from public.organization_members where organization_id=$1 and user_id=$2", [orgA, manager])).rows[0].role,
    "checkin_operator",
  );
  await db.query("select public.change_member_role($1,$2,'event_manager')", [orgA, manager]);
  await denied(
    () => db.query("select public.remove_organization_member($1,$2)", [orgA, ownerA]),
    "22023",
  );
  await db.query("select public.remove_organization_member($1,$2)", [orgA, manager]);
  assert.equal(
    (await db.query("select * from public.organization_members where organization_id=$1 and user_id=$2", [orgA, manager])).rows.length,
    0,
  );
});
test("database aggregates exceed API row caps and exclude other tenants", async () => {
  await admin();
  await db.query(
    "insert into public.events(organization_id,venue_id,title,starts_at,ends_at,capacity) select $1,$2,'event '||g,now(),now()+interval '1 hour',20 from generate_series(1,1005) g",
    [orgA, venueA],
  );
  await db.query(
    "insert into public.payments(organization_id,customer_id,amount,provider,idempotency_key,status) select $1,$2,1000,'test',gen_random_uuid(),'verified' from generate_series(1,1005)",
    [orgA, ownerA],
  );
  await db.query(
    "insert into public.payments(organization_id,customer_id,amount,provider,idempotency_key,status) values($1,$2,9000000,'test',gen_random_uuid(),'verified')",
    [orgB, ownerB],
  );
  await asUser(ownerA);
  const stats = (
    await db.query("select public.dashboard_metrics($1) metrics", [orgA])
  ).rows[0].metrics;
  assert.equal(stats.events, 1006);
  assert.equal(stats.revenue, 600500);
  assert.equal(
    stats.series.reduce((a, b) => a + b, 0),
    600500,
  );
  assert.equal(stats.series.length, 12);
  await denied(() => db.query("select public.dashboard_metrics($1)", [orgB]));
  await asUser(operator);
  const restricted = (
    await db.query("select public.dashboard_metrics($1) metrics", [orgA])
  ).rows[0].metrics;
  assert.equal(restricted.revenue, 0);
});
test("anonymous access and organization creation are denied", async () => {
  await admin();
  await db.exec("set role anon;");
  await denied(() => db.query("select * from public.venues"));
  await denied(() => db.query("select public.create_organization('forged')"));
});
