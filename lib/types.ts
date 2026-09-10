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
};
