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
  starts_at: string;
  ends_at: string;
  capacity: number;
  status: "draft" | "published" | "cancelled";
  venue_id: string;
  organization_id: string;
};
export type Booking = {
  id: string;
  venue_id: string;
  starts_at: string;
  ends_at: string;
  status: string;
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
  metrics: Metrics;
};
