"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Building2,
  CalendarDays,
  LogOut,
  Ticket,
  RefreshCw,
} from "lucide-react";
import { supabase } from "@/lib/supabase";
import { loadCustomerData, refreshOrderExpiry } from "@/lib/repository";
import { dataError } from "@/lib/errors";
import { date, number } from "@/lib/format";
import { RentalModule } from "./rental-module";
import { TicketsModule } from "./tickets-module";
import { PaymentsModule } from "./payments-module";
import { CertificatesModule } from "./certificates-module";

type CustomerData = Awaited<ReturnType<typeof loadCustomerData>>;
type Tab = "catalog" | "rental" | "tickets" | "payments" | "certificates";
type Selection = { kind: "venue" | "event"; id: string };
const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function readSelection() {
  const params = new URLSearchParams(window.location.search);
  const venues = params.getAll("venue");
  const events = params.getAll("event");
  if (!venues.length && !events.length) return { selection: null, error: "" };
  if (
    venues.length + events.length !== 1 ||
    !uuidPattern.test(venues[0] ?? events[0])
  )
    return {
      selection: null,
      error: "پیوند انتخاب سالن یا رویداد معتبر نیست؛ از فهرست انتخاب کنید.",
    };
  return {
    selection: {
      kind: venues.length ? "venue" : "event",
      id: (venues[0] ?? events[0]).toLowerCase(),
    } as Selection,
    error: "",
  };
}
const tabs: { id: Tab; label: string }[] = [
  { id: "catalog", label: "سالن‌ها و رویدادها" },
  { id: "rental", label: "اجاره سالن و تجهیزات" },
  { id: "tickets", label: "خرید و دریافت بلیت" },
  { id: "payments", label: "پرداخت و رسیدها" },
  { id: "certificates", label: "گواهی‌های من" },
];

export function CustomerPortal() {
  const [data, setData] = useState<CustomerData>();
  const [userId, setUserId] = useState("");
  const [ready, setReady] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("catalog");
  const [search, setSearch] = useState("");
  const [venueId, setVenueId] = useState("");
  const [eventId, setEventId] = useState("");
  const [selection, setSelection] = useState<Selection | null>(null);
  const [selectionError, setSelectionError] = useState("");
  const appliedSelection = useRef("");
  const generation = useRef(0);
  const currentUser = useRef("");
  const refresh = useCallback(async () => {
    if (!supabase) {
      setLoading(false);
      setError("اتصال پایگاه داده تنظیم نشده است.");
      return;
    }
    const version = ++generation.current;
    setLoading(true);
    setError("");
    try {
      const { data: auth, error: authError } = await supabase.auth.getUser();
      if (authError && authError.name !== "AuthSessionMissingError")
        throw authError;
      if (version !== generation.current) return;
      const nextUserId = auth.user?.id ?? "";
      if (currentUser.current !== nextUserId) {
        currentUser.current = nextUserId;
        setData(undefined);
        setVenueId("");
        setEventId("");
        setTab("catalog");
      }
      setUserId(nextUserId);
      setReady(true);
      if (!auth.user) {
        setData(undefined);
        return;
      }
      let next = await loadCustomerData(auth.user.id);
      const orgs = [
        ...new Set(
          [...next.bookings, ...next.payments].map(
            (row) => row.organization_id,
          ),
        ),
      ];
      for (const org of orgs) await refreshOrderExpiry(org);
      if (orgs.length) next = await loadCustomerData(auth.user.id);
      if (version === generation.current) setData(next);
    } catch (e) {
      if (version === generation.current) setError(dataError(e));
    } finally {
      if (version === generation.current) setLoading(false);
    }
  }, []);
  useEffect(() => {
    function restoreSelection() {
      const requested = readSelection();
      appliedSelection.current = "";
      setSelection(requested.selection);
      setSelectionError(requested.error);
      setVenueId("");
      setEventId("");
      setTab("catalog");
    }
    restoreSelection();
    window.addEventListener("popstate", restoreSelection);
    void refresh();
    const listener = supabase?.auth.onAuthStateChange((event, session) => {
      if (
        event === "SIGNED_IN" &&
        session?.user.id &&
        session.user.id !== currentUser.current
      ) {
        ++generation.current;
        setData(undefined);
        setVenueId("");
        setEventId("");
        setTab("catalog");
        setLoading(true);
      }
      if (event === "SIGNED_OUT") {
        ++generation.current;
        currentUser.current = "";
        setData(undefined);
        setUserId("");
        setReady(true);
        setLoading(false);
        setError("");
      }
      if (event === "SIGNED_IN" && session?.user.id !== currentUser.current)
        setTimeout(() => void refresh(), 0);
    });
    return () => {
      ++generation.current;
      window.removeEventListener("popstate", restoreSelection);
      listener?.data.subscription.unsubscribe();
    };
  }, [refresh]);

  useEffect(() => {
    if (!data || !userId) {
      appliedSelection.current = "";
      return;
    }
    if (!selection) return;
    const key = `${userId}:${selection.kind}:${selection.id}`;
    if (appliedSelection.current === key) return;
    appliedSelection.current = key;
    if (selection.kind === "venue") {
      const venue = data.venues.find(
        (item) => item.id === selection.id && item.active,
      );
      if (venue) {
        setVenueId(venue.id);
        setTab("rental");
        setSelectionError("");
        return;
      }
      setSelectionError(
        "سالن انتخاب‌شده پیدا نشد یا در حال حاضر قابل اجاره نیست؛ سالن دیگری انتخاب کنید.",
      );
    } else {
      const event = data.events.find(
        (item) =>
          item.id === selection.id &&
          item.status === "published" &&
          new Date(item.starts_at) > new Date(),
      );
      if (event) {
        setEventId(event.id);
        setTab("tickets");
        setSelectionError("");
        return;
      }
      setSelectionError(
        "رویداد انتخاب‌شده پیدا نشد یا فروش بلیت آن پایان یافته است؛ رویداد دیگری انتخاب کنید.",
      );
    }
    setVenueId("");
    setEventId("");
    setTab("catalog");
  }, [data, userId, selection]);

  function chooseSelection(next: Selection | null) {
    const url = new URL(window.location.href);
    url.searchParams.delete("venue");
    url.searchParams.delete("event");
    if (next) url.searchParams.set(next.kind, next.id);
    window.history.replaceState(window.history.state, "", url);
    appliedSelection.current = "";
    setSelection(next);
    setSelectionError("");
  }

  const loginParams = new URLSearchParams({ next: "customer" });
  if (selection) loginParams.set(selection.kind, selection.id);

  const normalizedSearch = search.trim().toLocaleLowerCase("fa");
  const visibleVenues =
    data?.venues.filter((v) =>
      `${v.name} ${v.address}`
        .toLocaleLowerCase("fa")
        .includes(normalizedSearch),
    ) ?? [];
  const visibleEvents =
    data?.events.filter(
      (e) =>
        e.status === "published" &&
        new Date(e.starts_at) > new Date() &&
        e.title.toLocaleLowerCase("fa").includes(normalizedSearch),
    ) ?? [];

  return (
    <main className="customer-shell" dir="rtl">
      <header className="customer-header">
        <Link href="/customer/" className="brand">
          <Building2 />
          <b>ای‌سالن</b>
        </Link>
        <div className="feature-actions">
          <Link href="/dashboard/">پنل مدیریت</Link>
          {userId && (
            <button
              className="secondary compact"
              onClick={() => void supabase?.auth.signOut()}
            >
              <LogOut size={15} /> خروج
            </button>
          )}
        </div>
      </header>
      <div className="page-heading">
        <div>
          <div className="eyebrow">از انتخاب سالن تا روز رویداد</div>
          <h1>رویداد بعدی شما از اینجا شروع می‌شود</h1>
          <p>اجاره کامل سالن با تجهیزات، خرید بلیت و پیگیری سفارش‌ها.</p>
        </div>
        <button
          className="secondary"
          disabled={loading}
          onClick={() => void refresh()}
        >
          <RefreshCw size={16} /> تازه‌سازی
        </button>
      </div>
      {error && (
        <div className="inline-error" role="alert">
          {error}
        </div>
      )}
      {selectionError && (
        <div className="inline-error" role="alert">
          {selectionError}
        </div>
      )}
      {loading && <p role="status">در حال دریافت اطلاعات…</p>}
      {ready && !userId && (
        <section className="panel settings-panel">
          <h2>ورود به حساب مشتری</h2>
          <p>برای دیدن سالن‌ها و ثبت سفارش وارد حساب شوید.</p>
          <Link className="primary" href={`/login/?${loginParams.toString()}`}>
            ورود یا ثبت‌نام
          </Link>
        </section>
      )}
      {userId && data && (
        <>
          <nav className="customer-tabs" aria-label="بخش‌های مشتری">
            {tabs.map((item) => (
              <button
                key={item.id}
                className={tab === item.id ? "primary" : "secondary"}
                onClick={() => {
                  chooseSelection(null);
                  setTab(item.id);
                }}
              >
                {item.label}
              </button>
            ))}
          </nav>
          <div className="customer-summary">
            <span>
              {number(
                data.bookings.filter((b) => b.status !== "cancelled").length,
              )}{" "}
              رزرو فعال
            </span>
            <span>
              {number(data.tickets.filter((t) => t.status === "issued").length)}{" "}
              بلیت صادرشده
            </span>
            <span>
              {number(
                data.payments.filter((p) => p.status === "pending").length,
              )}{" "}
              سفارش در انتظار پرداخت
            </span>
          </div>
          {tab === "catalog" && (
            <div className="feature-stack">
              <label className="search-field">
                <input
                  aria-label="جستجوی سالن یا رویداد"
                  placeholder="جستجوی سالن، آدرس یا رویداد"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </label>
              <h2>سالن‌های قابل اجاره</h2>
              <div className="customer-grid">
                {visibleVenues.map((v) => (
                  <article className="panel customer-card" key={v.id}>
                    {v.images[0] && (
                      <img src={v.images[0]} alt={v.name} loading="lazy" />
                    )}
                    <div>
                      <h3>{v.name}</h3>
                      <p>{v.address}</p>
                      <p>
                        ظرفیت {number(v.capacity)} نفر · {number(v.price)} تومان
                        برای بازه رزرو
                      </p>
                      <p>{v.facilities.join(" · ")}</p>
                      <button
                        className="primary"
                        onClick={() =>
                          chooseSelection({ kind: "venue", id: v.id })
                        }
                      >
                        انتخاب سالن و تجهیزات
                      </button>
                      <Link
                        className="secondary"
                        href={`/listing/?kind=venue&id=${encodeURIComponent(v.id)}`}
                      >
                        صفحهٔ عمومی
                      </Link>
                    </div>
                  </article>
                ))}
              </div>
              {!visibleVenues.length && (
                <p role="status">
                  {normalizedSearch
                    ? "سالنی با این جستجو پیدا نشد."
                    : "هنوز سالنی برای اجاره منتشر نشده است."}
                </p>
              )}
              <h2>رویدادهای پیش رو</h2>
              <div className="customer-grid">
                {visibleEvents.map((e) => (
                  <article className="panel customer-card" key={e.id}>
                    <div>
                      <CalendarDays />
                      <h3>{e.title}</h3>
                      <p>{e.description}</p>
                      <p>
                        {date(e.starts_at, {
                          day: "numeric",
                          month: "long",
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                      </p>
                      <button
                        className="primary"
                        onClick={() =>
                          chooseSelection({ kind: "event", id: e.id })
                        }
                      >
                        <Ticket size={16} /> انتخاب بلیت
                      </button>
                      <Link
                        className="secondary"
                        href={`/listing/?kind=event&id=${encodeURIComponent(e.id)}`}
                      >
                        صفحهٔ عمومی
                      </Link>
                    </div>
                  </article>
                ))}
              </div>
              {!visibleEvents.length && (
                <p role="status">
                  {normalizedSearch
                    ? "رویدادی با این جستجو پیدا نشد."
                    : "هنوز رویدادی برای روزهای آینده منتشر نشده است."}
                </p>
              )}
            </div>
          )}
          {tab === "rental" && (
            <RentalModule
              key={venueId || "rental"}
              initialVenueId={venueId}
              organizationId=""
              venues={data.venues}
              events={data.events}
              bookings={data.bookings}
              equipment={data.equipment}
              bookingEquipment={data.bookingEquipment}
              rentalReady
              role="customer"
              onRefresh={refresh}
            />
          )}
          {tab === "tickets" && (
            <TicketsModule
              key={`${userId}:${eventId || "tickets"}`}
              customerId={userId}
              initialEventId={eventId}
              events={data.events}
              ticketTypes={data.ticketTypes}
              tickets={data.tickets}
              role="customer"
              onRefresh={refresh}
            />
          )}
          {tab === "payments" && (
            <PaymentsModule
              payments={data.payments}
              bookings={data.bookings}
              venues={data.venues}
              role="customer"
              onRefresh={refresh}
            />
          )}
          {tab === "certificates" && (
            <CertificatesModule
              events={data.events}
              ticketTypes={data.ticketTypes}
              tickets={data.tickets}
              attendance={data.attendance}
              certificates={data.certificates}
              role="customer"
              onRefresh={refresh}
            />
          )}
        </>
      )}
    </main>
  );
}
