import { createClient } from "@supabase/supabase-js";
import type { Database } from "./database.types";
const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
const key =
  process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY ||
  process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
export const configured = !!url && !!key && /^https?:\/\//.test(url);
export const supabase = configured ? createClient<Database>(url!, key!) : null;
export function requireSupabase() {
  if (!supabase) throw new Error("Supabase is not configured");
  return supabase;
}
