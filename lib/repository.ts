import { z } from "zod";
import { requireSupabase } from "./supabase";
import { eventSchema, ticketTypeSchema, venueSchema } from "./validation";
import type { Database } from "./database.types";
import type {
  Event,
  EventInput,
  Organization,
  Ticket,
  TicketType,
  Equipment,
  Payment,
  Certificate,
  TeamMember,
  Venue,
  VenueInput,
  WorkspaceData,
} from "./types";

const pageSize = 500;
// Request every page in a deterministic order, avoiding PostgREST's default row cap.
export async function collectPages<T>(
  fetchPage: (
    from: number,
    to: number,
  ) => PromiseLike<{ data: T[] | null; error: unknown }>,
): Promise<T[]> {
  const rows: T[] = [];
  for (let from = 0; ; from += pageSize) {
    const result = await fetchPage(from, from + pageSize - 1);
    if (result.error) throw result.error;
    const page = result.data ?? [];
    rows.push(...page);
    if (page.length < pageSize) return rows;
  }
}
type DataTable =
  | "venues"
  | "events"
  | "bookings"
  | "venue_availability"
  | "ticket_types"
  | "tickets"
  | "attendance"
  | "venue_equipment"
  | "booking_equipment"
  | "payments"
  | "certificates";
type Row<T extends DataTable> = Database["public"]["Tables"][T]["Row"];
function isMissingRentalSchema(error: unknown) {
  if (!error || typeof error !== "object") return false;
  const code = "code" in error ? String(error.code) : "";
  return code === "PGRST205" || code === "42P01";
}
async function organizationRows<T extends DataTable>(table: T, orgId: string) {
  if (!orgId) throw new Error("Missing organization");
  const orderColumn = table === "booking_equipment" ? "booking_id" : "id";
  return collectPages<Row<T>>((from, to) => {
    let query = requireSupabase()
      .from(table as DataTable)
      .select("*")
      .eq("organization_id", orgId)
      .order(orderColumn);
    if (table === "booking_equipment") query = query.order("equipment_id");
    return query.range(from, to) as unknown as PromiseLike<{
      data: Row<T>[] | null;
      error: unknown;
    }>;
  });
}
const metricsSchema = z.object({
  events: z.number(),
  bookings: z.number(),
  revenue: z.number(),
  attendance: z.number(),
  issuedTickets: z.number(),
  series: z.array(z.number()).length(12),
  seriesMonths: z.array(z.string()).length(12),
});
export async function loadWorkspace(orgId: string): Promise<WorkspaceData> {
  await refreshOrderExpiry(orgId);
  const [
    venues,
    events,
    bookings,
    blocks,
    ticketTypes,
    tickets,
    attendance,
    certificates,
    payments,
    team,
    stats,
  ] = await Promise.all([
    organizationRows("venues", orgId),
    organizationRows("events", orgId),
    organizationRows("bookings", orgId),
    organizationRows("venue_availability", orgId),
    organizationRows("ticket_types", orgId),
    organizationRows("tickets", orgId),
    organizationRows("attendance", orgId),
    organizationRows("certificates", orgId),
    organizationRows("payments", orgId),
    loadTeamMembers(orgId),
    requireSupabase().rpc("dashboard_metrics", { org: orgId }),
  ]);
  if (stats.error) throw stats.error;
  let equipment: Row<"venue_equipment">[] = [];
  let bookingEquipment: Row<"booking_equipment">[] = [];
  let rentalReady = true;
  try {
    [equipment, bookingEquipment] = await Promise.all([
      organizationRows("venue_equipment", orgId),
      organizationRows("booking_equipment", orgId),
    ]);
  } catch (error) {
    if (!isMissingRentalSchema(error)) throw error;
    rentalReady = false;
  }
  return {
    venues,
    events: events.sort((a, b) => a.starts_at.localeCompare(b.starts_at)),
    bookings,
    blocks,
    ticketTypes,
    tickets,
    attendance,
    certificates,
    equipment,
    bookingEquipment,
    rentalReady,
    payments,
    team,
    metrics: metricsSchema.parse(stats.data),
  };
}
export async function refreshOrderExpiry(orgId: string) {
  const { error } = await requireSupabase().rpc("refresh_order_expiry", {
    p_org: orgId,
  });
  // A rolling frontend update must not break installations awaiting migration 0010.
  if (error && error.code !== "PGRST202") throw error;
}

export async function loadCustomerData(userId: string) {
  const db = requireSupabase();
  const venues: Venue[] = [];
  for (let offset = 0; ; offset += 500) {
    const { data, error } = await db.rpc("customer_venue_catalog", {
      p_offset: offset,
    });
    if (error) throw error;
    const page = data as unknown as Venue[];
    venues.push(...page);
    if (page.length < 500) break;
  }
  const [
    bookings,
    tickets,
    payments,
    events,
    ticketTypes,
    equipment,
    bookingEquipment,
    attendance,
    certificates,
  ] = await Promise.all([
    collectPages((from, to) =>
      db
        .from("bookings")
        .select("*")
        .eq("customer_id", userId)
        .order("id")
        .range(from, to),
    ),
    collectPages((from, to) =>
      db
        .from("tickets")
        .select("*")
        .eq("customer_id", userId)
        .order("id")
        .range(from, to),
    ),
    collectPages((from, to) =>
      db
        .from("payments")
        .select("*")
        .eq("customer_id", userId)
        .order("id")
        .range(from, to),
    ),
    collectPages((from, to) =>
      db.from("events").select("*").order("id").range(from, to),
    ),
    collectPages((from, to) =>
      db.from("ticket_types").select("*").order("id").range(from, to),
    ),
    collectPages((from, to) =>
      db
        .from("venue_equipment")
        .select("*")
        .eq("active", true)
        .order("id")
        .range(from, to),
    ),
    collectPages((from, to) =>
      db
        .from("booking_equipment")
        .select("*")
        .order("booking_id")
        .order("equipment_id")
        .range(from, to),
    ),
    collectPages((from, to) =>
      db.from("attendance").select("*").order("id").range(from, to),
    ),
    collectPages((from, to) =>
      db.from("certificates").select("*").order("id").range(from, to),
    ),
  ]);
  const bookingIds = new Set(bookings.map((b) => b.id));
  const ticketIds = new Set(tickets.map((t) => t.id));
  // Explicitly filter history even when the user also has a staff role.
  return {
    venues,
    bookings,
    tickets,
    payments,
    events,
    ticketTypes,
    equipment,
    bookingEquipment: bookingEquipment.filter((b) =>
      bookingIds.has(b.booking_id),
    ),
    attendance: attendance.filter((a) => ticketIds.has(a.ticket_id)),
    certificates: certificates.filter((c) => ticketIds.has(c.ticket_id)),
  };
}
export async function loadTeamMembers(orgId: string): Promise<TeamMember[]> {
  if (!orgId) return [];
  const db = requireSupabase();
  const members = await collectPages<{
    organization_id: string;
    user_id: string;
    role: TeamMember["role"];
  }>(
    (from, to) =>
      db
        .from("organization_members")
        .select("organization_id,user_id,role")
        .eq("organization_id", orgId)
        .order("user_id")
        .range(from, to) as unknown as PromiseLike<{
        data:
          | {
              organization_id: string;
              user_id: string;
              role: TeamMember["role"];
            }[]
          | null;
        error: unknown;
      }>,
  );
  if (!members.length) return [];
  let profiles: { id: string; full_name: string; email?: string }[];
  try {
    profiles = await collectPages<{
      id: string;
      full_name: string;
      email: string;
    }>(
      (from, to) =>
        db
          .from("users")
          .select("id,full_name,email")
          .in(
            "id",
            members.map((member) => member.user_id),
          )
          .order("id")
          .range(from, to) as unknown as PromiseLike<{
          data: { id: string; full_name: string; email: string }[] | null;
          error: unknown;
        }>,
    );
  } catch (error) {
    const failure = error as { code?: string; message?: string };
    if (failure?.code !== "42703" || !failure.message?.includes("users.email"))
      throw error;
    // Older installations do not have the team migration yet.
    profiles = await collectPages<{ id: string; full_name: string }>(
      (from, to) =>
        db
          .from("users")
          .select("id,full_name")
          .in(
            "id",
            members.map((member) => member.user_id),
          )
          .order("id")
          .range(from, to),
    );
  }
  return members.map((member) => {
    const profile = profiles.find((item) => item.id === member.user_id);
    return {
      ...member,
      full_name: profile?.full_name ?? "کاربر بدون نام",
      email: profile?.email ?? "",
    };
  });
}
export async function loadIdentity(userId: string) {
  const db = requireSupabase();
  const [profileResult, members, organizations] = await Promise.all([
    db
      .from("users")
      .select("full_name,is_super_admin")
      .eq("id", userId)
      .single(),
    collectPages((from, to) =>
      db
        .from("organization_members")
        .select("organization_id,role")
        .eq("user_id", userId)
        .order("organization_id")
        .range(from, to),
    ),
    collectPages((from, to) =>
      db.from("organizations").select("id,name").order("id").range(from, to),
    ),
  ]);
  if (profileResult.error) throw profileResult.error;
  const profile = profileResult.data;
  const available = organizations.flatMap((o) => {
    const role = profile.is_super_admin
      ? "super_admin"
      : members.find((m) => m.organization_id === o.id)?.role;
    return role ? [{ ...o, role } as Organization] : [];
  });
  return { profile, organizations: available };
}
export async function persistVenue(
  orgId: string,
  input: VenueInput,
  existing?: Venue,
) {
  if (!orgId) throw new Error("Missing organization");
  const clean = venueSchema.parse(input);
  const db = requireSupabase();
  const result = existing
    ? await db
        .from("venues")
        .update(clean)
        .eq("organization_id", orgId)
        .eq("id", existing.id)
        .eq("updated_at", existing.updated_at ?? "")
        .select()
        .single()
    : await db
        .from("venues")
        .insert({ ...clean, organization_id: orgId })
        .select()
        .single();
  if (result.error) throw result.error;
  return result.data;
}
export async function persistEvent(
  orgId: string,
  input: EventInput,
  existing?: Event,
) {
  if (!orgId) throw new Error("Missing organization");
  const clean = eventSchema.parse(input);
  const db = requireSupabase();
  const result = existing
    ? await db
        .from("events")
        .update(clean)
        .eq("organization_id", orgId)
        .eq("id", existing.id)
        .select()
        .single()
    : await db
        .from("events")
        .insert({ ...clean, organization_id: orgId })
        .select()
        .single();
  if (result.error) throw result.error;
  return result.data;
}
export async function cancelEvent(orgId: string, eventId: string) {
  const { data, error } = await requireSupabase()
    .from("events")
    .update({ status: "cancelled" })
    .eq("organization_id", orgId)
    .eq("id", eventId)
    .select()
    .single();
  if (error) throw error;
  return data;
}
export async function createTicketType(
  eventId: string,
  input: {
    name: string;
    kind: "free" | "paid" | "vip";
    price: number;
    capacity: number;
  },
) {
  const clean = ticketTypeSchema.parse(input);
  const { data, error } = await requireSupabase().rpc("create_ticket_type", {
    p_event_id: eventId,
    p_name: clean.name,
    p_kind: clean.kind,
    p_price: clean.price,
    p_capacity: clean.capacity,
  });
  if (error) throw error;
  return data;
}
export async function removeTicketType(ticketTypeId: string) {
  const { data, error } = await requireSupabase().rpc("delete_ticket_type", {
    p_ticket_type_id: ticketTypeId,
  });
  if (error) throw error;
  return data;
}
export async function purchaseTickets(
  eventId: string,
  ticketTypeId: string,
  quantity: number,
  idempotencyKey = crypto.randomUUID(),
) {
  const { data, error } = await requireSupabase().rpc("purchase_tickets", {
    p_event_id: eventId,
    p_ticket_type_id: ticketTypeId,
    p_quantity: quantity,
    p_idempotency_key: idempotencyKey,
  });
  if (error) throw error;
  return data;
}
export async function checkInTicket(token: string) {
  const { data, error } = await requireSupabase().rpc("check_in", { token });
  if (error) throw error;
  return data;
}

export async function issueCertificate(ticketId: string) {
  const { data, error } = await requireSupabase().rpc("issue_certificate", {
    p_ticket_id: ticketId,
  });
  if (error) throw error;
  return data;
}

export async function verifyCertificate(verificationCode: string) {
  const { data, error } = await requireSupabase().rpc("verify_certificate", {
    p_verification_code: verificationCode,
  });
  if (error) throw error;
  return data;
}
export async function saveEquipment(
  venueId: string,
  input: {
    name: string;
    category: string;
    quantity: number;
    unit_price: number;
    details: string;
    active: boolean;
  },
  existing?: Equipment,
) {
  const { data, error } = await requireSupabase().rpc("save_venue_equipment", {
    p_equipment_id: existing?.id ?? null,
    p_venue_id: venueId,
    p_name: input.name,
    p_category: input.category,
    p_quantity: input.quantity,
    p_unit_price: input.unit_price,
    p_details: input.details,
    p_active: input.active,
  });
  if (error) throw error;
  return data;
}
export async function removeEquipment(equipmentId: string) {
  const { data, error } = await requireSupabase().rpc(
    "delete_venue_equipment",
    {
      p_equipment_id: equipmentId,
    },
  );
  if (error) throw error;
  return data;
}
export async function createVenueRental(input: {
  venueId: string;
  eventId?: string;
  startsAt: string;
  endsAt: string;
  note: string;
  equipment: Array<{ equipment_id: string; quantity: number }>;
}) {
  const { data, error } = await requireSupabase().rpc("create_venue_rental", {
    p_venue_id: input.venueId,
    p_event_id: input.eventId || null,
    p_starts_at: input.startsAt,
    p_ends_at: input.endsAt,
    p_note: input.note,
    p_equipment: input.equipment,
  });
  if (error) throw error;
  return data;
}
export async function changeBookingStatus(
  bookingId: string,
  status: "confirmed" | "cancelled",
) {
  const { data, error } = await requireSupabase().rpc("change_booking_status", {
    p_booking_id: bookingId,
    p_status: status,
  });
  if (error) throw error;
  return data;
}
export async function createBookingPayment(
  bookingId: string,
  provider: "zarinpal" | "saman" = "zarinpal",
) {
  const { data, error } = await requireSupabase().rpc(
    "create_booking_payment",
    {
      p_booking_id: bookingId,
      p_provider: provider,
    },
  );
  if (error) throw error;
  return data;
}
export async function startGatewayCheckout(
  paymentId: string,
  provider: "zarinpal" | "saman",
) {
  const { data, error } = await requireSupabase().functions.invoke(
    "payment-create",
    {
      body: { paymentId, gateway: provider },
    },
  );
  if (error) await throwPaymentError(error);
  if (!data?.redirect)
    throw { code: "APP_ERROR", message: "پاسخ درگاه پرداخت ناقص است." };
  return data;
}
async function throwPaymentError(error: unknown): Promise<never> {
  if (
    error &&
    typeof error === "object" &&
    "context" in error &&
    error.context instanceof Response
  ) {
    const body = await error.context
      .clone()
      .json()
      .catch(() => null);
    if (typeof body?.error === "string")
      throw { code: "APP_ERROR", message: body.error };
  }
  throw error;
}
export async function addOrganizationMember(
  organizationId: string,
  email: string,
  role: TeamMember["role"],
) {
  const { data, error } = await requireSupabase().rpc(
    "add_organization_member",
    {
      p_organization_id: organizationId,
      p_email: email,
      p_role: role,
    },
  );
  if (error) throw error;
  return data;
}
export async function changeMemberRole(
  organizationId: string,
  userId: string,
  role: TeamMember["role"],
) {
  const { data, error } = await requireSupabase().rpc("change_member_role", {
    p_organization_id: organizationId,
    p_user_id: userId,
    p_role: role,
  });
  if (error) throw error;
  return data;
}
export async function removeOrganizationMember(
  organizationId: string,
  userId: string,
) {
  const { data, error } = await requireSupabase().rpc(
    "remove_organization_member",
    {
      p_organization_id: organizationId,
      p_user_id: userId,
    },
  );
  if (error) throw error;
  return data;
}
export async function removeVenue(orgId: string, venue: Venue) {
  const { error } = await requireSupabase()
    .from("venues")
    .delete()
    .eq("organization_id", orgId)
    .eq("id", venue.id)
    .eq("updated_at", venue.updated_at ?? "")
    .select("id")
    .single();
  if (error) throw error;
}
export async function createBlock(
  orgId: string,
  venueId: string,
  starts_at: string,
  ends_at: string,
) {
  if (
    !orgId ||
    !venueId ||
    !Number.isFinite(Date.parse(starts_at)) ||
    !Number.isFinite(Date.parse(ends_at)) ||
    Date.parse(ends_at) <= Date.parse(starts_at)
  )
    throw { code: "22023" };
  const { data, error } = await requireSupabase()
    .from("venue_availability")
    .insert({
      organization_id: orgId,
      venue_id: venueId,
      starts_at,
      ends_at,
      label: "عدم دسترسی",
    })
    .select()
    .single();
  if (error) throw error;
  return data;
}
export async function removeBlock(orgId: string, id: string) {
  const { error } = await requireSupabase()
    .from("venue_availability")
    .delete()
    .eq("organization_id", orgId)
    .eq("id", id)
    .select("id")
    .single();
  if (error) throw error;
}

export async function cancelTicketPayment(paymentId: string) {
  const { error } = await requireSupabase().rpc("cancel_ticket_payment", {
    p_payment_id: paymentId,
  });
  if (error) throw error;
}

export async function recheckPayment(paymentId: string) {
  const { data, error } = await requireSupabase().functions.invoke(
    "payment-status",
    { body: { paymentId } },
  );
  if (error) await throwPaymentError(error);
  return data as { status: string; message?: string };
}
