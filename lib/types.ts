export type Role =
  | "super_admin"
  | "venue_owner"
  | "event_manager"
  | "checkin_operator"
  | "customer";
export type Venue = {
  id: string;
  organization_id: string;
  name: string;
  address: string;
  capacity: number;
  price: number;
  facilities: string[];
  images: string[];
  active: boolean;
  created_at?: string;
  updated_at?: string;
};
export type Event = {
  id: string;
  title: string;
  description: string;
  starts_at: string;
  ends_at: string;
  capacity: number;
  status: "draft" | "published" | "cancelled";
  venue_id: string;
  organization_id: string;
  created_at?: string;
};
export type EventInput = Pick<
  Event,
  | "title"
  | "description"
  | "starts_at"
  | "ends_at"
  | "capacity"
  | "status"
  | "venue_id"
>;
export type TicketKind = "free" | "paid" | "vip";
export type TicketType = {
  id: string;
  organization_id: string;
  event_id: string;
  name: string;
  kind: TicketKind;
  price: number;
  capacity: number;
};
export type Ticket = {
  id: string;
  organization_id: string;
  event_id: string;
  ticket_type_id: string;
  customer_id: string;
  qr_token: string;
  payment_id?: string | null;
  status: "reserved" | "issued" | "cancelled";
  created_at: string;
};
export type Attendance = {
  id: string;
  organization_id: string;
  ticket_id: string;
  operator_id: string;
  checked_in_at: string;
};
export type Certificate = {
  id: string;
  organization_id: string;
  ticket_id: string;
  verification_code: string;
  issued_at: string;
};
export type Booking = {
  id: string;
  organization_id: string;
  customer_id: string;
  event_id?: string | null;
  venue_id: string;
  starts_at: string;
  ends_at: string;
  status: string;
  total_amount?: number;
  customer_note?: string;
  expires_at?: string | null;
  closure_reason?: string | null;
  created_at?: string;
};
export type Equipment = {
  id: string;
  organization_id: string;
  venue_id: string;
  name: string;
  category: string;
  quantity: number;
  unit_price: number;
  details: string;
  active: boolean;
  created_at?: string;
};
export type BookingEquipment = {
  booking_id: string;
  organization_id: string;
  equipment_id: string;
  quantity: number;
  unit_price: number;
};
export type Payment = {
  id: string;
  organization_id: string;
  booking_id?: string | null;
  customer_id: string;
  amount: number;
  currency: "IRR" | string;
  provider: string;
  provider_reference?: string | null;
  status: "pending" | "verified" | "failed" | "refunded" | string;
  metadata?: Record<string, unknown>;
  checkout_started_at?: string | null;
  expires_at?: string | null;
  verified_at?: string | null;
  created_at: string;
};
export type TeamMember = {
  organization_id: string;
  user_id: string;
  role: Role;
  full_name: string;
  email: string;
};
export type Metrics = {
  events: number;
  bookings: number;
  revenue: number;
  attendance: number;
  series: number[];
  issuedTickets: number;
  seriesMonths: string[];
};
export type VenueInput = Omit<
  Venue,
  "id" | "organization_id" | "created_at" | "updated_at"
>;
export type Availability = {
  id: string;
  organization_id: string;
  venue_id: string;
  starts_at: string;
  ends_at: string;
  label: string;
};
export type Organization = { id: string; name: string; role: Role };
export type WorkspaceData = {
  venues: Venue[];
  events: Event[];
  bookings: Booking[];
  blocks: Availability[];
  ticketTypes: TicketType[];
  tickets: Ticket[];
  attendance: Attendance[];
  certificates: Certificate[];
  equipment: Equipment[];
  bookingEquipment: BookingEquipment[];
  rentalReady: boolean;
  payments: Payment[];
  team: TeamMember[];
  metrics: Metrics;
};
