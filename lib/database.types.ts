import type {
  Venue,
  Event,
  EventInput,
  Booking,
  Availability,
  Role,
  TicketType,
  Ticket,
  Attendance,
} from "./types";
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
      events: Table<Event, EventInput & { organization_id: string }>;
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
      tickets: Table<Ticket>;
      ticket_types: Table<TicketType>;
    };
    Views: Record<string, never>;
    Functions: {
      create_organization: { Args: { org_name: string }; Returns: string };
      dashboard_metrics: { Args: { org: string }; Returns: Json };
      create_ticket_type: {
        Args: {
          p_event_id: string;
          p_name: string;
          p_kind: string;
          p_price: number;
          p_capacity: number;
        };
        Returns: string;
      };
      delete_ticket_type: { Args: { p_ticket_type_id: string }; Returns: boolean };
      purchase_tickets: {
        Args: {
          p_event_id: string;
          p_ticket_type_id: string;
          p_quantity: number;
          p_idempotency_key: string;
        };
        Returns: Json;
      };
      check_in: { Args: { token: string }; Returns: string };
    };
    Enums: { app_role: Role };
    CompositeTypes: Record<string, never>;
  };
};
