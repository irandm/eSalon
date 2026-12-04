"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { supabase } from "@/lib/supabase";
import { loadIdentity, loadWorkspace } from "@/lib/repository";
import { dataError } from "@/lib/errors";
import type { Organization, WorkspaceData } from "@/lib/types";
type Status = "unconfigured" | "loading" | "ready" | "signed-out" | "error";
export const emptyData = (): WorkspaceData => ({
  venues: [],
  events: [],
  bookings: [],
  blocks: [],
  ticketTypes: [],
  tickets: [],
  attendance: [],
  certificates: [],
  equipment: [],
  bookingEquipment: [],
  rentalReady: false,
  payments: [],
  team: [],
  metrics: {
    events: 0,
    bookings: 0,
    revenue: 0,
    attendance: 0,
    issuedTickets: 0,
    series: Array(12).fill(0),
    seriesMonths: [],
  },
});
export function useWorkspaceData() {
  const [status, setStatus] = useState<Status>(
    supabase ? "loading" : "unconfigured",
  );
  const [organizations, setOrganizations] = useState<Organization[]>([]),
    [organization, setOrganization] = useState<Organization>();
  const [profileName, setProfileName] = useState(""),
    [data, setData] = useState<WorkspaceData>(emptyData),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false);
  const [dataReady, setDataReady] = useState(false);
  const request = useRef(0),
    identityRequest = useRef(0),
    selected = useRef(""),
    currentUser = useRef<string | null>(null);
  const reset = useCallback(() => {
    ++request.current;
    ++identityRequest.current;
    selected.current = "";
    setOrganizations([]);
    setOrganization(undefined);
    setData(emptyData());
    setDataReady(false);
    setProfileName("");
    setError("");
    setLoading(false);
  }, []);
  const refresh = useCallback(async (id = selected.current) => {
    if (!id) return;
    const version = ++request.current;
    setLoading(true);
    setError("");
    try {
      const next = await loadWorkspace(id);
      if (version === request.current && id === selected.current) {
        setData(next);
        setDataReady(true);
      }
    } catch (e) {
      console.error("[e-salon] workspace load failed", e);
      if (version === request.current) {
        setDataReady(false);
        setData(emptyData());
        setError(dataError(e));
      }
    } finally {
      if (version === request.current) setLoading(false);
    }
  }, []);
  const selectOrganization = useCallback(
    async (next: Organization) => {
      selected.current = next.id;
      setOrganization(next);
      setData(emptyData());
      setDataReady(false);
      await refresh(next.id);
    },
    [refresh],
  );
  const initialize = useCallback(async () => {
    if (!supabase) return;
    reset();
    setStatus("loading");
    const generation = identityRequest.current;
    try {
      const { data: auth, error: authError } = await supabase.auth.getUser();
      if (generation !== identityRequest.current) return;
      if (authError) {
        const authMessage = authError.message?.toLowerCase?.() ?? "";
        if (
          authError.name === "AuthSessionMissingError" ||
          authError.status === 401 ||
          authMessage.includes("jwt") ||
          authMessage.includes("refresh token")
        ) {
          // A stale token must not leave the workspace in a permanent generic
          // connection-error state. Clear only the local session and let the
          // user sign in again against the configured Supabase project.
          void supabase.auth.signOut({ scope: "local" });
          currentUser.current = null;
          setStatus("signed-out");
          return;
        }
        throw authError;
      }
      if (!auth.user) {
        setStatus("signed-out");
        return;
      }
      currentUser.current = auth.user.id;
      const identity = await loadIdentity(auth.user.id);
      if (generation !== identityRequest.current) return;
      setOrganizations(identity.organizations);
      setProfileName(
        identity.profile.full_name || auth.user.email || "حساب کاربری",
      );
      if (identity.organizations[0])
        await selectOrganization(identity.organizations[0]);
      if (generation === identityRequest.current) setStatus("ready");
    } catch (e) {
      console.error("[e-salon] identity load failed", e);
      if (generation === identityRequest.current) {
        setError(dataError(e));
        setStatus("error");
      }
    }
  }, [reset, selectOrganization]);
  useEffect(() => {
    if ("serviceWorker" in navigator)
      void navigator.serviceWorker.register("/sw.js").catch(() => {});
    if (!supabase) return;
    void initialize();
    // Never await Supabase operations inside the auth callback (auth lock).
    const { data: listener } = supabase.auth.onAuthStateChange(
      (event, session) => {
        if (event === "SIGNED_OUT") {
          currentUser.current = null;
          reset();
          setStatus("signed-out");
        } else if (
          event === "SIGNED_IN" &&
          session?.user.id !== currentUser.current
        ) {
          currentUser.current = session?.user.id ?? null;
          reset();
          setStatus("loading");
          setTimeout(() => void initialize(), 0);
        }
      },
    );
    return () => {
      listener.subscription.unsubscribe();
      ++request.current;
      ++identityRequest.current;
    };
  }, [initialize, reset]);
  return {
    userId: currentUser.current,
    status,
    organizations,
    organization,
    profileName,
    data,
    setData,
    error,
    loading,
    dataReady,
    refresh,
    initialize,
    selectOrganization,
  };
}
