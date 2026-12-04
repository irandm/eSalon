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
  Equipment,
  BookingEquipment,
  Payment,
  Certificate,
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
        email: string;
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
      venue_equipment: Table<Equipment>;
      booking_equipment: Table<BookingEquipment>;
      venue_availability: Table<Availability, Omit<Availability, "id">>;
      payments: Table<Payment>;
      attendance: Table<{
        id: string;
        organization_id: string;
        ticket_id: string;
        operator_id: string;
        checked_in_at: string;
      }>;
      certificates: Table<Certificate>;
      tickets: Table<Ticket>;
      ticket_types: Table<TicketType>;
    };
    Views: Record<string, never>;
    Functions: {
      refresh_order_expiry: { Args: { p_org: string }; Returns: undefined };
      customer_venue_catalog: { Args: { p_offset?: number }; Returns: Json };
      public_listing: { Args: { p_kind: string; p_id: string }; Returns: Json };
      public_catalog: {
        Args: {
          p_kind: string;
          p_search?: string;
          p_min_capacity?: number;
          p_max_price?: number;
          p_offset?: number;
          p_day?: string;
        };
        Returns: Json;
      };
      public_venue_schedule: {
        Args: { p_venue_id: string; p_day: string };
        Returns: Json;
      };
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
      delete_ticket_type: {
        Args: { p_ticket_type_id: string };
        Returns: boolean;
      };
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
      save_venue_equipment: {
        Args: {
          p_equipment_id: string | null;
          p_venue_id: string;
          p_name: string;
          p_category: string;
          p_quantity: number;
          p_unit_price: number;
          p_details: string;
          p_active: boolean;
        };
        Returns: string;
      };
      delete_venue_equipment: {
        Args: { p_equipment_id: string };
        Returns: boolean;
      };
      create_venue_rental: {
        Args: {
          p_venue_id: string;
          p_event_id: string | null;
          p_starts_at: string;
          p_ends_at: string;
          p_note: string;
          p_equipment: Json;
        };
        Returns: Json;
      };
      change_booking_status: {
        Args: { p_booking_id: string; p_status: string };
        Returns: boolean;
      };
      create_booking_payment: {
        Args: { p_booking_id: string; p_provider?: string };
        Returns: Json;
      };
      verify_payment_webhook: {
        Args: {
          p_payment_id: string;
          p_provider_reference: string;
          p_amount: number;
        };
        Returns: Json;
      };
      add_organization_member: {
        Args: { p_organization_id: string; p_email: string; p_role?: Role };
        Returns: string;
      };
      change_member_role: {
        Args: { p_organization_id: string; p_user_id: string; p_role: Role };
        Returns: boolean;
      };
      remove_organization_member: {
        Args: { p_organization_id: string; p_user_id: string };
        Returns: boolean;
      };
      cancel_ticket_payment: {
        Args: { p_payment_id: string };
        Returns: boolean;
      };
      issue_certificate: { Args: { p_ticket_id: string }; Returns: string };
      verify_certificate: {
        Args: { p_verification_code: string };
        Returns: Json;
      };
    };
    Enums: { app_role: Role };
    CompositeTypes: Record<string, never>;
  };
};
