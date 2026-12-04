import { before, after, test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { PGlite } from "@electric-sql/pglite";
import { btree_gist } from "@electric-sql/pglite/contrib/btree_gist";

// PGlite runs the actual PostgreSQL functions/RLS but has one connection. These
// tests cover authorization and owner invariants; multi-session lock contention
// requires native PostgreSQL and is not claimed as an integration test here.
const db = new PGlite({ extensions: { btree_gist } });
const owner = "10000000-0000-0000-0000-000000000001";
const otherOwner = "10000000-0000-0000-0000-000000000002";
const member = "10000000-0000-0000-0000-000000000003";
const ownerEmail = "owner@example.test";
const otherEmail = "other@example.test";
const memberEmail = "member@example.test";

async function asUser(user) {
  await db.exec("reset role; set role authenticated;");
  await db.query("select set_config('request.jwt.claim.sub',$1,false)", [
    user ?? "",
  ]);
}

async function newOrganization() {
  await asUser(owner);
  return (
    await db.query("select public.create_organization('Team integrity') id")
  ).rows[0].id;
}

async function roleIn(org, user = owner) {
  await db.exec("reset role");
  return (
    await db.query(
      "select role from public.organization_members where organization_id=$1 and user_id=$2",
      [org, user],
    )
  ).rows[0]?.role;
}

const denied = (operation, code = "42501") =>
  assert.rejects(operation, (error) => error.code === code);

before(async () => {
  await db.exec(`
    create role anon; create role authenticated; create role service_role bypassrls;
    create schema auth;
    create table auth.users(id uuid primary key,email text,raw_user_meta_data jsonb default '{}');
    create function auth.uid() returns uuid language sql stable as
      $$select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid$$;
    grant usage on schema auth,public to anon,authenticated,service_role;
    grant execute on function auth.uid() to anon,authenticated,service_role;
  `);
  for (const migration of [
    "0001_initial",
    "0002_repair",
    "0006_team_management",
    "0011_team_integrity",
  ]) {
    await db.exec(
      await readFile(
        new URL(`../supabase/migrations/${migration}.sql`, import.meta.url),
        "utf8",
      ),
    );
  }
  // Running the new repair twice is safe on already-upgraded installations.
  await db.exec(
    await readFile(
      new URL(
        "../supabase/migrations/0011_team_integrity.sql",
        import.meta.url,
      ),
      "utf8",
    ),
  );
  for (const [id, email] of [
    [owner, ownerEmail],
    [otherOwner, otherEmail],
    [member, memberEmail],
  ]) {
    await db.query("insert into auth.users(id,email) values($1,$2)", [
      id,
      email,
    ]);
  }
});

after(() => db.close());

test("adding an existing sole owner cannot bypass last-owner protection", async () => {
  const org = await newOrganization();
  await denied(
    db.query("select public.add_organization_member($1,$2,'customer')", [
      org,
      `  ${ownerEmail.toUpperCase()}  `,
    ]),
    "22023",
  );
  assert.equal(await roleIn(org), "venue_owner");
  await asUser(owner);
  assert.equal(
    (
      await db.query(
        "select public.add_organization_member($1,$2,'venue_owner') id",
        [org, ownerEmail],
      )
    ).rows[0].id,
    owner,
  );
});

test("all owner removal routes preserve the last owner", async () => {
  const org = await newOrganization();
  await denied(
    db.query("select public.change_member_role($1,$2,'event_manager')", [
      org,
      owner,
    ]),
    "22023",
  );
  await denied(
    db.query("select public.remove_organization_member($1,$2)", [org, owner]),
    "22023",
  );
  assert.equal(await roleIn(org), "venue_owner");
});

test("existing-member additions still allow authorized role changes and ownership transfer", async () => {
  const org = await newOrganization();
  await db.query(
    "select public.add_organization_member($1,$2,'checkin_operator')",
    [org, memberEmail],
  );
  await db.query(
    "select public.add_organization_member($1,$2,'event_manager')",
    [org, memberEmail],
  );
  assert.equal(await roleIn(org, member), "event_manager");
  await asUser(owner);
  await db.query("select public.add_organization_member($1,$2,'venue_owner')", [
    org,
    otherEmail,
  ]);
  await db.query("select public.add_organization_member($1,$2,'customer')", [
    org,
    ownerEmail,
  ]);
  assert.equal(await roleIn(org), "customer");
  assert.equal(await roleIn(org, otherOwner), "venue_owner");
});

test("a demoted owner cannot act using their prior authority", async () => {
  const org = await newOrganization();
  await db.query("select public.add_organization_member($1,$2,'venue_owner')", [
    org,
    otherEmail,
  ]);
  await asUser(otherOwner);
  await db.query("select public.change_member_role($1,$2,'customer')", [
    org,
    owner,
  ]);
  await asUser(owner);
  await denied(
    db.query("select public.remove_organization_member($1,$2)", [
      org,
      otherOwner,
    ]),
  );
  await denied(
    db.query("select public.change_member_role($1,$2,'customer')", [
      org,
      otherOwner,
    ]),
  );
  await denied(
    db.query("select public.add_organization_member($1,$2,'venue_owner')", [
      org,
      ownerEmail,
    ]),
  );
  assert.equal(await roleIn(org, otherOwner), "venue_owner");
});

test("team administration cannot mutate another organization or its member roles", async () => {
  const org = await newOrganization();
  await asUser(otherOwner);
  const otherOrg = (
    await db.query("select public.create_organization('Other tenant') id")
  ).rows[0].id;
  await db.query("select public.add_organization_member($1,$2,'customer')", [
    otherOrg,
    memberEmail,
  ]);
  await asUser(owner);
  await denied(
    db.query("select public.add_organization_member($1,$2,'venue_owner')", [
      otherOrg,
      ownerEmail,
    ]),
  );
  await denied(
    db.query("select public.change_member_role($1,$2,'venue_owner')", [
      otherOrg,
      member,
    ]),
  );
  await denied(
    db.query("select public.remove_organization_member($1,$2)", [
      otherOrg,
      member,
    ]),
  );
  await denied(
    db.query("select public.change_member_role($1,$2,'customer')", [
      org,
      otherOwner,
    ]),
    "23503",
  );
  assert.equal(await roleIn(otherOrg, member), "customer");
});

test("invalid roles, unauthenticated calls and direct membership writes are rejected", async () => {
  const org = await newOrganization();
  await denied(
    db.query("select public.add_organization_member($1,$2,'super_admin')", [
      org,
      memberEmail,
    ]),
    "22023",
  );
  await denied(
    db.query("select public.add_organization_member($1,$2,null)", [
      org,
      memberEmail,
    ]),
    "22023",
  );
  await denied(
    db.query("select public.change_member_role($1,$2,null)", [org, owner]),
    "22023",
  );
  await denied(
    db.query(
      "update public.organization_members set role='customer' where organization_id=$1",
      [org],
    ),
  );
  await denied(
    db.query(
      "delete from public.organization_members where organization_id=$1",
      [org],
    ),
  );
  await asUser(null);
  await denied(
    db.query("select public.add_organization_member($1,$2,'customer')", [
      org,
      memberEmail,
    ]),
  );
  await denied(
    db.query("select public.change_member_role($1,$2,'customer')", [
      org,
      owner,
    ]),
  );
  await denied(
    db.query("select public.remove_organization_member($1,$2)", [org, owner]),
  );
  assert.equal(await roleIn(org), "venue_owner");
});
