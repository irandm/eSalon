import type { Venue, Event, Booking, Availability, Role } from "./types";
export type Json =
  | string
  | number
  | boolean
  | null
  | { [key: string]: Json | undefined }
  | Json[];
type Table<Row, Insert = Partial<Row>> = {
  Row: Row;
  Insert: Insert;
  Update: Partial<Insert>;
  Relationships: [];
};
export type Database = {
  public: {
    Tables: {
      users: Table<{
        id: string;
        full_name: string;
        is_super_admin: boolean;
        created_at: string;
      }>;
      organizations: Table<{ id: string; name: string; created_at: string }>;
      organization_members: Table<{
        organization_id: string;
        user_id: string;
        role: Role;
      }>;
      venues: Table<
        Venue,
        Omit<Venue, "id" | "created_at" | "updated_at"> & { id?: string }
      >;
      events: Table<Event>;
      bookings: Table<
        Booking & { organization_id: string; customer_id: string }
      >;
      venue_availability: Table<Availability, Omit<Availability, "id">>;
      payments: Table<{
        id: string;
        organization_id: string;
        customer_id: string;
        amount: number;
        status: string;
        created_at: string;
      }>;
      attendance: Table<{
        id: string;
        organization_id: string;
        ticket_id: string;
        operator_id: string;
        checked_in_at: string;
      }>;
      tickets: Table<{
        id: string;
        organization_id: string;
        customer_id: string;
        status: string;
      }>;
    };
    Views: Record<string, never>;
    Functions: {
      create_organization: { Args: { org_name: string }; Returns: string };
      dashboard_metrics: { Args: { org: string }; Returns: Json };
    };
    Enums: { app_role: Role };
    CompositeTypes: Record<string, never>;
  };
};
