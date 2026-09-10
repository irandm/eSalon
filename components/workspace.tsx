"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  LayoutDashboard,
  Building2,
  CalendarDays,
  Ticket,
  CreditCard,
  ScanLine,
  ChartNoAxesCombined,
  Settings,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Plus,
  ArrowUpLeft,
  ArrowDownToLine,
  Search,
  Bell,
  Menu,
  X,
  Users,
  MapPin,
  ArrowUpRight,
  Ellipsis,
  Check,
  LogIn,
  LogOut,
  CircleHelp,
  SlidersHorizontal,
  Clock3,
  Wifi,
  Mic2,
  Armchair,
  LoaderCircle,
} from "lucide-react";
import * as Dialog from "@radix-ui/react-dialog";
import { supabase } from "@/lib/supabase";
import {
  demoVenues,
  demoEvents,
  demoMetrics,
  demoBookings,
  number,
  date,
} from "@/lib/demo";
import type { Venue, Event, Metrics, Booking, Role } from "@/lib/types";
import { VenueDialog } from "./venue-dialog";
type View =
  | "dashboard"
  | "venues"
  | "events"
  | "bookings"
  | "tickets"
  | "payments"
  | "attendance"
  | "reports"
  | "settings";
const nav = [
  { id: "dashboard", label: "نمای کلی", icon: LayoutDashboard },
  { id: "venues", label: "مدیریت سالن‌ها", icon: Building2 },
  { id: "events", label: "رویدادها", icon: CalendarDays },
  { id: "bookings", label: "رزروها", icon: Ticket },
  { id: "tickets", label: "بلیت‌ها", icon: Ticket },
  { id: "payments", label: "تراکنش‌ها", icon: CreditCard },
  { id: "attendance", label: "حضور و غیاب", icon: ScanLine },
  { id: "reports", label: "گزارش‌ها", icon: ChartNoAxesCombined },
] as const;
export function Workspace({ initialView }: { initialView: View }) {
  const [view, setView] = useState<View>(initialView),
    [mobile, setMobile] = useState(false),
    [demo, setDemo] = useState(!supabase),
    [ready, setReady] = useState(!supabase),
    [loggedIn, setLoggedIn] = useState(false),
    [org, setOrg] = useState("demo"),
    [orgName, setOrgName] = useState("مجموعه آفتاب"),
    [role, setRole] = useState<Role>("venue_owner");
  const [venues, setVenues] = useState<Venue[]>(supabase ? [] : demoVenues),
    [events, setEvents] = useState<Event[]>(supabase ? [] : demoEvents),
    [bookings, setBookings] = useState<Booking[]>(supabase ? [] : demoBookings),
    [metrics, setMetrics] = useState<Metrics>(
      supabase
        ? {
            events: 0,
            bookings: 0,
            revenue: 0,
            attendance: 0,
            series: Array(12).fill(0),
          }
        : demoMetrics,
    );
  const [query, setQuery] = useState(""),
    [filter, setFilter] = useState("all"),
    [dialog, setDialog] = useState(false),
    [editing, setEditing] = useState<Venue>(),
    [toast, setToast] = useState(""),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(false),
    [calendarVenue, setCalendarVenue] = useState<Venue>(),
    [monthOffset, setMonthOffset] = useState(0),
    [blocks, setBlocks] = useState<
      {
        id: string;
        venue_id: string;
        starts_at: string;
        ends_at: string;
        label: string;
      }[]
    >([]),
    [range, setRange] = useState("month");
  const canManage = demo || role === "venue_owner" || role === "super_admin";
  const load = useCallback(async (orgId: string) => {
    if (!supabase) return;
    const start = new Date();
    start.setUTCMonth(start.getUTCMonth() - 11, 1);
    start.setUTCHours(0, 0, 0, 0);
    const results = await Promise.all([
      supabase
        .from("venues")
        .select("*")
        .eq("organization_id", orgId)
        .order("created_at"),
      supabase
        .from("events")
        .select("*")
        .eq("organization_id", orgId)
        .order("starts_at"),
      supabase
        .from("bookings")
        .select("*")
        .eq("organization_id", orgId)
        .order("starts_at"),
      supabase
        .from("payments")
        .select("amount,created_at")
        .eq("organization_id", orgId)
        .eq("status", "verified")
        .gte("created_at", start.toISOString()),
      supabase
        .from("attendance")
        .select("id", { count: "exact", head: true })
        .eq("organization_id", orgId),
      supabase
        .from("venue_availability")
        .select("*")
        .eq("organization_id", orgId),
    ]);
    if (results.some((r) => r.error))
      throw new Error(
        "دریافت اطلاعات انجام نشد. اتصال و دسترسی سازمان را بررسی کنید.",
      );
    const [v, e, b, p, a, availability] = results;
    setVenues(v.data ?? []);
    setEvents(e.data ?? []);
    setBookings(b.data ?? []);
    setBlocks(availability.data ?? []);
    const series = Array(12).fill(0);
    for (const payment of p.data ?? []) {
      const d = new Date(payment.created_at);
      const i =
        (d.getUTCFullYear() - start.getUTCFullYear()) * 12 +
        d.getUTCMonth() -
        start.getUTCMonth();
      if (i >= 0 && i < 12) series[i] += Number(payment.amount) / 10;
    }
    setMetrics({
      events: e.data?.length ?? 0,
      bookings: b.data?.filter((x) => x.status !== "cancelled").length ?? 0,
      revenue: (p.data ?? []).reduce((s, x) => s + Number(x.amount) / 10, 0),
      attendance: a.count ?? 0,
      series,
    });
  }, []);
  useEffect(() => {
    if ("serviceWorker" in navigator)
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    if (!supabase) return;
    let active = true;
    async function initialize() {
      try {
        const { data, error } = await supabase!.auth.getUser();
        if (error || !data.user) {
          if (active) {
            setReady(true);
            setLoggedIn(false);
          }
          return;
        }
        setLoggedIn(true);
        setDemo(false);
        const { data: members, error: memberError } = await supabase!
          .from("organization_members")
          .select("organization_id,role,organizations(name)")
          .eq("user_id", data.user.id)
          .limit(1);
        if (memberError) throw memberError;
        const member = members?.[0];
        if (member) {
          setOrg(member.organization_id);
          setRole(member.role);
          const organization = member.organizations as unknown as {
            name: string;
          };
          setOrgName(organization?.name ?? "سازمان من");
          await load(member.organization_id);
        } else {
          setOrg("");
          setOrgName("سازمان من");
        }
      } catch {
        setError(
          "بارگذاری فضای کاری انجام نشد. لطفاً صفحه را دوباره بارگذاری کنید.",
        );
      } finally {
        if (active) setReady(true);
      }
    }
    void initialize();
    return () => {
      active = false;
    };
  }, [load]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 4000);
    return () => clearTimeout(t);
  }, [toast]);
  function changeView(next: View) {
    setView(next);
    setQuery("");
    setFilter("all");
    setMobile(false);
  }
  async function saveVenue(data: Omit<Venue, "id" | "organization_id">) {
    if (demo) {
      setVenues((current) =>
        editing
          ? current.map((v) => (v.id === editing.id ? { ...v, ...data } : v))
          : [
              ...current,
              { ...data, id: crypto.randomUUID(), organization_id: org },
            ],
      );
    } else {
      if (!supabase) throw new Error("اتصال برقرار نیست");
      const result = editing
        ? await supabase
            .from("venues")
            .update(data)
            .eq("id", editing.id)
            .eq("organization_id", org)
            .select()
            .single()
        : await supabase
            .from("venues")
            .insert({ ...data, organization_id: org })
            .select()
            .single();
      if (result.error)
        throw new Error("ذخیره سالن انجام نشد. دسترسی خود را بررسی کنید.");
      await load(org);
    }
    setToast(
      demo
        ? "سالن در نسخه نمایشی ذخیره شد؛ با بازخوانی صفحه پاک می‌شود."
        : "اطلاعات سالن ذخیره شد.",
    );
  }
  function exportReport() {
    const rows = [
      ["گزارش", "مقدار"],
      ["رویدادها", metrics.events],
      ["رزروها", metrics.bookings],
      ["درآمد (تومان)", metrics.revenue],
      ["حضور", metrics.attendance],
    ];
    const blob = new Blob(
      ["\ufeff" + rows.map((r) => r.join(",")).join("\r\n")],
      { type: "text/csv;charset=utf-8" },
    );
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "e-salon-report.csv";
    a.click();
    URL.revokeObjectURL(url);
    setToast("گزارش دریافت شد.");
  }
  const filteredVenues = venues
    .filter((v) => v.name.includes(query) || v.address.includes(query))
    .filter(
      (v) => filter === "all" || (filter === "active" ? v.active : !v.active),
    );
  const filteredEvents = events.filter((e) => e.title.includes(query));
  if (!ready)
    return (
      <main className="loading">
        <LoaderCircle className="animate-spin" />
        در حال بارگذاری فضای کاری…
      </main>
    );
  if (supabase && !loggedIn)
    return (
      <main className="loading">
        <Building2 size={40} />
        <h1>به ای‌سالن خوش آمدید</h1>
        <p>برای دسترسی به فضای کاری وارد شوید.</p>
        <Link href="/login/" className="primary">
          ورود یا ثبت‌نام
        </Link>
      </main>
    );
  return (
    <div className="workspace">
      <a className="skip-link" href="#main">
        رفتن به محتوای اصلی
      </a>
      {mobile && (
        <button
          className="mobile-scrim"
          aria-label="بستن منو"
          onClick={() => setMobile(false)}
        />
      )}
      <aside className={`sidebar ${mobile ? "mobile-open" : ""}`}>
        <Link href="/" className="brand">
          <span className="brand-mark">
            <Building2 size={27} />
          </span>
          <b dir="ltr">
            e Salon<span>مدیریت رویداد و سالن</span>
          </b>
        </Link>
        <button className="organization" onClick={() => changeView("settings")}>
          <span className="org-avatar">آ</span>
          <span>
            {orgName}
            <small>فضای کاری سازمانی</small>
          </span>
          <ChevronDown size={16} />
        </button>
        <div className="nav-label">فضای کاری</div>
        <nav>
          {nav.map((item) => (
            <button
              key={item.id}
              className={`nav-item ${view === item.id ? "selected" : ""}`}
              onClick={() => changeView(item.id)}
            >
              <item.icon size={20} />
              <span>{item.label}</span>
              {item.id === "events" && (
                <span className="nav-count">{number(events.length)}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <button className="nav-item" onClick={() => changeView("settings")}>
            <Settings size={20} />
            تنظیمات
          </button>
          <button className="nav-item" onClick={() => setNotice(true)}>
            <CircleHelp size={20} />
            راهنما و پشتیبانی
          </button>
          <div className="plan-card">
            <span className="plan-icon">✦</span>
            <strong>فضای بیشتر برای ایده‌های شما</strong>
            <p>سالن‌ها و رویدادهایتان را یکجا مدیریت کنید.</p>
            <button onClick={() => changeView("venues")}>
              مدیریت سالن‌ها <ArrowUpLeft size={16} />
            </button>
          </div>
          <div className="profile">
            <div className="avatar">م آ</div>
            <span>
              مدیر مجموعه
              <small>
                {demo
                  ? "حساب نمایشی"
                  : role === "venue_owner"
                    ? "مالک سالن"
                    : "عضو سازمان"}
              </small>
            </span>
            {demo ? (
              <Link href="/login/" aria-label="ورود">
                <LogIn size={18} />
              </Link>
            ) : (
              <button
                aria-label="خروج"
                onClick={async () => {
                  await supabase?.auth.signOut();
                  window.location.assign("/login/");
                }}
              >
                <LogOut size={18} />
              </button>
            )}
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div className="breadcrumb">
            <button
              className="mobile-menu icon-button"
              aria-label="بازکردن منو"
              onClick={() => setMobile(true)}
            >
              <Menu />
            </button>
            <span>فضای کاری</span>
            <ChevronLeft size={14} />
            <strong>
              {nav.find((n) => n.id === view)?.label ?? "تنظیمات"}
            </strong>
          </div>
          <div className="top-actions">
            <span className="today">
              {date(demo ? "2026-09-10" : new Date().toISOString(), {
                weekday: "long",
                day: "numeric",
                month: "long",
                year: "numeric",
              })}
            </span>
            <span className="divider" />
            <button
              className="icon-button"
              aria-label="اعلان‌ها"
              onClick={() => setNotice(true)}
            >
              <Bell size={20} />
            </button>
            <span className="avatar small">م آ</span>
          </div>
        </header>
        <main id="main" className="content">
          {demo && (
            <div className="demo-banner">
              <span>
                <span className="demo-dot" />
                نسخه نمایشی{" "}
                <span className="demo-note">— اطلاعات این فضا نمونه است.</span>
              </span>
              <Link href="/login/">
                ورود به حساب <ArrowUpLeft size={14} />
              </Link>
            </div>
          )}
          {error && (
            <div className="error" role="alert">
              {error}
            </div>
          )}
          <div className="page-heading">
            <div>
              <div className="eyebrow">
                {view === "dashboard" ? "یک نگاه، همه‌چیز" : "فضای کاری شما"}
              </div>
              <h1>
                {view === "dashboard"
                  ? "نمای کلی مجموعه"
                  : view === "venues"
                    ? "مدیریت سالن‌ها"
                    : (nav.find((n) => n.id === view)?.label ??
                      "تنظیمات مجموعه")}
              </h1>
              <p>
                {view === "dashboard"
                  ? "خوش آمدید! اینجا نبض رویدادهای شماست."
                  : view === "venues"
                    ? "فضای مناسب برای هر رویداد، با مدیریت یکپارچه."
                    : "اطلاعات و فعالیت‌های مجموعه شما"}
              </p>
            </div>
            <div className="heading-actions">
              {view === "venues" ? (
                canManage && (
                  <button
                    className="primary"
                    onClick={() => {
                      setEditing(undefined);
                      setDialog(true);
                    }}
                  >
                    <Plus size={18} />
                    افزودن سالن
                  </button>
                )
              ) : (
                <>
                  <button className="secondary" onClick={exportReport}>
                    <ArrowDownToLine size={17} />
                    دریافت گزارش
                  </button>
                  <button
                    className="primary"
                    onClick={() => changeView("venues")}
                  >
                    <Plus size={18} />
                    مدیریت سالن‌ها
                  </button>
                </>
              )}
            </div>
          </div>
          {!demo && !org ? (
            <OrganizationSetup
              onCreated={async (id, name) => {
                setOrg(id);
                setOrgName(name);
                setRole("venue_owner");
                await load(id);
              }}
            />
          ) : (
            <>
              {view === "dashboard" && (
                <>
                  <div className="stats-grid">
                    {[
                      {
                        label: "کل رویدادها",
                        value: metrics.events,
                        icon: CalendarDays,
                        change: "۱۲",
                        caption: "رویداد برگزارشده",
                        color: "green",
                      },
                      {
                        label: "رزروهای ثبت‌شده",
                        value: metrics.bookings,
                        icon: Ticket,
                        change: "۱۸",
                        caption: "رزرو سالن و رویداد",
                        color: "blue",
                      },
                      {
                        label: "درآمد کل",
                        value: metrics.revenue,
                        icon: CreditCard,
                        change: "۲۴",
                        caption: "تومان",
                        color: "orange",
                      },
                      {
                        label: "حضور شرکت‌کنندگان",
                        value: metrics.attendance,
                        icon: Users,
                        change: "۸",
                        caption: "ورود ثبت‌شده",
                        color: "purple",
                      },
                    ].map((s, i) => (
                      <section className="stat-card" key={s.label}>
                        <div className="stat-top">
                          <span>{s.label}</span>
                          <span className={`stat-icon ${s.color}`}>
                            <s.icon size={20} />
                          </span>
                        </div>
                        <div className="stat-value">
                          {number(s.value)}
                          {i === 2 && <small>تومان</small>}
                        </div>
                        <div className="stat-footer">
                          {demo ? (
                            <>
                              <span className="growth">
                                <ArrowUpRight size={13} />
                                {s.change}٪
                              </span>
                              <span>نسبت به ماه قبل</span>
                            </>
                          ) : (
                            <span>{s.caption}</span>
                          )}
                          <svg viewBox="0 0 80 28" aria-hidden="true">
                            <path
                              d={
                                i % 2
                                  ? "M1 25L12 17L23 21L33 9L43 14L53 4L65 9L79 1"
                                  : "M1 24L12 22L23 25L34 12L43 15L55 7L65 10L79 2"
                              }
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="1.7"
                            />
                          </svg>
                        </div>
                      </section>
                    ))}
                  </div>
                  <div className="analytics-grid">
                    <section className="panel revenue-panel">
                      <div className="panel-heading">
                        <div>
                          <h2>روند درآمد</h2>
                          <p>نمایی از عملکرد مالی مجموعه</p>
                        </div>
                        <div className="segmented">
                          <button
                            className={range === "month" ? "active" : ""}
                            onClick={() => setRange("month")}
                          >
                            ماهانه
                          </button>
                          <button
                            className={range === "quarter" ? "active" : ""}
                            onClick={() => setRange("quarter")}
                          >
                            فصلی
                          </button>
                        </div>
                      </div>
                      <div className="chart-key">
                        <span />
                        درآمد <small>(تومان)</small>
                        <b>{number(metrics.revenue)}</b>
                      </div>
                      <RevenueChart
                        values={
                          range === "month"
                            ? metrics.series
                            : [0, 1, 2, 3].map((i) =>
                                metrics.series
                                  .slice(i * 3, i * 3 + 3)
                                  .reduce((a, b) => a + b, 0),
                              )
                        }
                        demo={demo}
                      />
                    </section>
                    <section className="panel attendance-panel">
                      <div className="panel-heading">
                        <h2>وضعیت حضور</h2>
                        <Users size={18} />
                      </div>
                      <div
                        className="donut"
                        style={
                          {
                            "--percentage": `${demo ? 78 : 0}%`,
                          } as React.CSSProperties
                        }
                      >
                        <div>
                          <strong>
                            {demo ? "۷۸٪" : number(metrics.attendance)}
                          </strong>
                          <span>{demo ? "نرخ مشارکت" : "ورود ثبت‌شده"}</span>
                        </div>
                      </div>
                      <p>
                        {demo
                          ? "از مجموع ۱٬۶۰۰ بلیت صادرشده"
                          : "آمار حضور ثبت‌شده در مجموعه"}
                      </p>
                      <div className="legend-row">
                        <span>
                          <i className="legend-dot green-dot" />
                          حاضر
                        </span>
                        <b>{number(metrics.attendance)}</b>
                      </div>
                      <div className="legend-row">
                        <span>
                          <i className="legend-dot light-dot" />
                          {demo ? "غایب" : "منبع اطلاعات"}
                        </span>
                        <b>{demo ? "۳۵۲" : "ثبت ورود"}</b>
                      </div>
                    </section>
                  </div>
                  <div className="lower-grid">
                    <section className="panel events-panel">
                      <div className="panel-heading">
                        <div className="title-with-count">
                          <h2>رویدادهای پیش رو</h2>
                          <span>{number(events.length)} رویداد</span>
                        </div>
                        <button
                          className="text-button"
                          onClick={() => changeView("events")}
                        >
                          همه رویدادها <ChevronLeft size={15} />
                        </button>
                      </div>
                      <EventTable events={events.slice(0, 4)} venues={venues} />
                    </section>
                    <section className="panel calendar-panel">
                      <Calendar
                        monthOffset={monthOffset}
                        setMonthOffset={setMonthOffset}
                        events={events}
                        demo={demo}
                      />
                    </section>
                  </div>
                  <div className="workspace-footer">
                    <span>
                      با تمرکز روی رویدادها، بقیه را به ای‌سالن بسپارید.
                    </span>
                    <span dir="ltr">e Salon © 2026</span>
                  </div>
                </>
              )}
              {view === "venues" && (
                <>
                  <div className="filter-bar">
                    <div className="search-field">
                      <Search size={18} />
                      <input
                        aria-label="جستجوی سالن"
                        placeholder="جستجوی نام سالن یا آدرس…"
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                      />
                    </div>
                    <select
                      aria-label="وضعیت سالن"
                      value={filter}
                      onChange={(e) => setFilter(e.target.value)}
                    >
                      <option value="all">همه سالن‌ها</option>
                      <option value="active">سالن‌های فعال</option>
                      <option value="inactive">سالن‌های غیرفعال</option>
                    </select>
                    <span>{number(filteredVenues.length)} سالن</span>
                  </div>
                  <div className="venue-grid">
                    {filteredVenues.map((v, i) => (
                      <section className="panel venue-card" key={v.id}>
                        <div className={`venue-visual venue-visual-${i % 3}`}>
                          {v.images[0] ? (
                            <img
                              src={v.images[0]}
                              alt={v.name}
                              onError={(e) => {
                                e.currentTarget.style.display = "none";
                              }}
                            />
                          ) : (
                            <>
                              <Building2 size={66} strokeWidth={1} />
                              <span>فضای برگزاری رویداد</span>
                            </>
                          )}
                          <span
                            className={`status ${v.active ? "published" : "draft"}`}
                          >
                            {v.active ? "فعال" : "غیرفعال"}
                          </span>
                        </div>
                        <div className="venue-body">
                          <h2>{v.name}</h2>
                          <p>
                            <MapPin size={15} />
                            {v.address}
                          </p>
                          <div className="venue-meta">
                            <span>
                              <Users size={17} />
                              {number(v.capacity)} نفر
                            </span>
                            <strong>
                              {number(v.price)} <small>تومان</small>
                            </strong>
                          </div>
                          <div className="facilities">
                            {v.facilities.map((f) => (
                              <span key={f}>{f}</span>
                            ))}
                          </div>
                          <div className="venue-actions">
                            <button
                              className="secondary"
                              onClick={() => {
                                setCalendarVenue(v);
                                setMonthOffset(0);
                              }}
                            >
                              <CalendarDays size={16} />
                              تقویم رزرو
                            </button>
                            {canManage && (
                              <button
                                className="text-button"
                                onClick={() => {
                                  setEditing(v);
                                  setDialog(true);
                                }}
                              >
                                ویرایش <ArrowUpLeft size={16} />
                              </button>
                            )}
                          </div>
                        </div>
                      </section>
                    ))}
                  </div>
                  {!filteredVenues.length && (
                    <Empty text="سالنی پیدا نشد. نام دیگری جستجو کنید یا سالن جدید بسازید." />
                  )}
                </>
              )}
              {view === "events" && (
                <section className="panel">
                  <div className="panel-heading">
                    <h2>فهرست رویدادها</h2>
                    <div className="search-field">
                      <Search size={17} />
                      <input
                        aria-label="جستجوی رویداد"
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        placeholder="جستجوی رویداد…"
                      />
                    </div>
                  </div>
                  <EventTable events={filteredEvents} venues={venues} />
                  <p className="module-note">
                    ایجاد رویداد و فروش بلیت در مرحله بعد توسعه فعال می‌شود.
                  </p>
                </section>
              )}
              {view === "bookings" && (
                <section className="panel">
                  <div className="panel-heading">
                    <h2>تاریخچه رزروها</h2>
                  </div>
                  <div className="table-scroll">
                    <table>
                      <thead>
                        <tr>
                          <th>سالن</th>
                          <th>تاریخ</th>
                          <th>ساعت شروع</th>
                          <th>وضعیت</th>
                        </tr>
                      </thead>
                      <tbody>
                        {bookings.map((b) => (
                          <tr key={b.id}>
                            <td>
                              {venues.find((v) => v.id === b.venue_id)?.name ??
                                "—"}
                            </td>
                            <td>{date(b.starts_at)}</td>
                            <td>
                              {date(b.starts_at, {
                                hour: "2-digit",
                                minute: "2-digit",
                              })}
                            </td>
                            <td>
                              <span className="status published">
                                {b.status === "confirmed"
                                  ? "تأییدشده"
                                  : b.status === "pending"
                                    ? "در انتظار"
                                    : "لغوشده"}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {!bookings.length && (
                    <Empty text="هنوز رزروی ثبت نشده است." />
                  )}
                </section>
              )}
              {view === "reports" && (
                <section className="panel report-panel">
                  <ChartNoAxesCombined size={40} />
                  <h2>گزارش عملکرد مجموعه</h2>
                  <p>
                    تعداد رویدادها، رزروها، درآمد و حضور را در قالب CSV دریافت
                    کنید.
                  </p>
                  <button className="primary" onClick={exportReport}>
                    <ArrowDownToLine size={18} />
                    دریافت گزارش CSV
                  </button>
                </section>
              )}
              {view === "settings" && (
                <section className="panel settings-panel">
                  <h2>اطلاعات فضای کاری</h2>
                  <dl>
                    <dt>نام مجموعه</dt>
                    <dd>{orgName}</dd>
                    <dt>محیط</dt>
                    <dd>
                      {demo ? "نسخه نمایشی — تغییرات موقت" : "متصل به Supabase"}
                    </dd>
                    <dt>منطقه زمانی</dt>
                    <dd>تهران</dd>
                    <dt>واحد نمایش قیمت</dt>
                    <dd>تومان (پرداخت‌ها در پایگاه داده: ریال)</dd>
                  </dl>
                  <p className="module-note">
                    نقش اعضا باید توسط مدیر مجاز در پایگاه داده تخصیص داده شود.
                  </p>
                </section>
              )}
              {["tickets", "payments", "attendance"].includes(view) && (
                <Empty
                  text={
                    view === "tickets"
                      ? "فروش بلیت و صدور QR در مرحله بعد توسعه فعال می‌شود."
                      : view === "payments"
                        ? "اتصال درگاه پرداخت و تأیید تراکنش در مرحله بعد توسعه فعال می‌شود."
                        : "اسکن QR و ثبت ورود در مرحله بعد توسعه فعال می‌شود."
                  }
                />
              )}
            </>
          )}
        </main>
      </div>
      <VenueDialog
        open={dialog}
        onOpenChange={setDialog}
        venue={editing}
        onSave={saveVenue}
      />
      <Dialog.Root open={notice} onOpenChange={setNotice}>
        <Dialog.Portal>
          <Dialog.Overlay className="dialog-overlay" />
          <Dialog.Content className="dialog-content compact-dialog" dir="rtl">
            <Dialog.Title>مرکز اطلاع‌رسانی</Dialog.Title>
            <Dialog.Description>
              پیام‌های مربوط به فضای کاری شما
            </Dialog.Description>
            <Dialog.Close className="dialog-close" aria-label="بستن">
              <X size={20} />
            </Dialog.Close>
            <div className="notice">
              <Check size={20} />
              <p>
                {demo
                  ? "شما در نسخه نمایشی هستید. از بخش سالن‌ها می‌توانید ساخت، ویرایش و تقویم را امتحان کنید."
                  : "اعلان جدیدی ندارید. برای مدیریت سالن‌ها از منوی فضای کاری استفاده کنید."}
              </p>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
      <Dialog.Root
        open={!!calendarVenue}
        onOpenChange={(v) => {
          if (!v) setCalendarVenue(undefined);
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="dialog-overlay" />
          <Dialog.Content className="dialog-content" dir="rtl">
            <Dialog.Title>تقویم {calendarVenue?.name}</Dialog.Title>
            <Dialog.Description>
              روزهای رزروشده و زمان‌های غیرقابل رزرو
            </Dialog.Description>
            <Dialog.Close className="dialog-close" aria-label="بستن">
              <X size={20} />
            </Dialog.Close>
            <Calendar
              monthOffset={monthOffset}
              setMonthOffset={setMonthOffset}
              events={events.filter((e) => e.venue_id === calendarVenue?.id)}
              demo={demo}
            />
            <div className="availability-list">
              {bookings
                .filter(
                  (b) =>
                    b.venue_id === calendarVenue?.id &&
                    b.status !== "cancelled",
                )
                .map((b) => (
                  <p key={b.id}>
                    <Clock3 size={16} />
                    {date(b.starts_at)} ·{" "}
                    {date(b.starts_at, { hour: "2-digit", minute: "2-digit" })}{" "}
                    تا {date(b.ends_at, { hour: "2-digit", minute: "2-digit" })}
                    <span className="status published">رزروشده</span>
                  </p>
                ))}
              {blocks
                .filter((b) => b.venue_id === calendarVenue?.id)
                .map((b) => (
                  <p key={b.id}>
                    {date(b.starts_at)} — {b.label}
                    <span className="status draft">مسدود</span>
                  </p>
                ))}
            </div>
            {canManage && calendarVenue && (
              <form
                className="availability-form"
                onSubmit={async (e) => {
                  e.preventDefault();
                  const form = e.currentTarget;
                  const f = new FormData(form);
                  const starts_at = String(f.get("start")) + "T00:00:00+03:30",
                    ends_at = String(f.get("end")) + "T00:00:00+03:30";
                  if (new Date(ends_at) <= new Date(starts_at)) {
                    setToast("پایان باید بعد از شروع باشد.");
                    return;
                  }
                  const value = {
                    venue_id: calendarVenue.id,
                    starts_at,
                    ends_at,
                    label: "عدم دسترسی",
                  };
                  if (demo) {
                    if (
                      bookings.some(
                        (b) =>
                          b.venue_id === value.venue_id &&
                          b.status !== "cancelled" &&
                          new Date(b.starts_at) < new Date(ends_at) &&
                          new Date(starts_at) < new Date(b.ends_at),
                      )
                    ) {
                      setToast("این بازه با رزرو موجود تداخل دارد.");
                      return;
                    }
                    setBlocks((b) => [
                      ...b,
                      { ...value, id: crypto.randomUUID() },
                    ]);
                  } else {
                    const { error } = await supabase!
                      .from("venue_availability")
                      .insert({ ...value, organization_id: org });
                    if (error) {
                      setToast(
                        "ثبت انجام نشد؛ تداخل رزرو یا دسترسی را بررسی کنید.",
                      );
                      return;
                    }
                    await load(org);
                  }
                  form.reset();
                  setToast("بازه غیرقابل رزرو ثبت شد.");
                }}
              >
                <h3>ثبت بازه غیرقابل رزرو</h3>
                <div className="form-row">
                  <label>
                    از تاریخ (میلادی)
                    <input type="date" name="start" required />
                  </label>
                  <label>
                    تا تاریخ (غیرشامل)
                    <input type="date" name="end" required />
                  </label>
                </div>
                <button className="primary">مسدود کردن بازه</button>
              </form>
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
      {toast && (
        <div className="toast" role="status">
          <Check size={18} />
          {toast}
        </div>
      )}
    </div>
  );
}
function Empty({ text }: { text: string }) {
  return (
    <section className="panel empty-state">
      <Building2 size={42} strokeWidth={1.3} />
      <h2>همه‌چیز از اینجا شروع می‌شود</h2>
      <p>{text}</p>
    </section>
  );
}
function EventTable({ events, venues }: { events: Event[]; venues: Venue[] }) {
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            <th>نام رویداد</th>
            <th>تاریخ برگزاری</th>
            <th>ظرفیت</th>
            <th>وضعیت</th>
          </tr>
        </thead>
        <tbody>
          {events.map((e, i) => (
            <tr key={e.id}>
              <td>
                <div className="event-cell">
                  <span className={`event-icon event-${i % 4}`}>
                    <CalendarDays size={18} />
                  </span>
                  <span>
                    <strong>{e.title}</strong>
                    <small>
                      {venues.find((v) => v.id === e.venue_id)?.name ?? "سالن"}
                    </small>
                  </span>
                </div>
              </td>
              <td>
                {date(e.starts_at)}
                <small>
                  {date(e.starts_at, { hour: "2-digit", minute: "2-digit" })}
                </small>
              </td>
              <td>
                {number(e.capacity)} <span className="muted">نفر</span>
              </td>
              <td>
                <span className={`status ${e.status}`}>
                  {e.status === "published"
                    ? "منتشرشده"
                    : e.status === "draft"
                      ? "پیش‌نویس"
                      : "لغوشده"}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!events.length && <Empty text="هنوز رویدادی ثبت نشده است." />}
    </div>
  );
}
function RevenueChart({ values, demo }: { values: number[]; demo: boolean }) {
  const max = Math.max(...values, 1);
  return (
    <div
      className="chart"
      role="img"
      aria-label={`نمودار درآمد ${values.map((v) => number(v)).join("، ")}`}
    >
      <div className="chart-y">
        {[1, 0.75, 0.5, 0.25, 0].map((v) => (
          <span key={v}>{number(Math.round(max * v))}</span>
        ))}
      </div>
      <div className="chart-plot">
        <div className="chart-grid">
          {[0, 1, 2, 3, 4].map((i) => (
            <i key={i} />
          ))}
        </div>
        <div className="chart-bars">
          {values.map((v, i) => (
            <div className="bar-group" key={i}>
              <div
                className={`chart-bar ${i === values.length - 3 ? "highlight" : ""}`}
                style={{ height: `${Math.max((v / max) * 100, 1)}%` }}
                title={`${number(v)} ${demo ? "واحد نمایشی" : "تومان"}`}
              />
            </div>
          ))}
        </div>
        <div className="chart-labels">
          {(values.length === 4
            ? ["فصل ۱", "فصل ۲", "فصل ۳", "فصل ۴"]
            : demo
              ? [
                  "مهر",
                  "آبان",
                  "آذر",
                  "دی",
                  "بهمن",
                  "اسفند",
                  "فروردین",
                  "اردیبهشت",
                  "خرداد",
                  "تیر",
                  "مرداد",
                  "شهریور",
                ]
              : Array.from({ length: 12 }, (_, i) => {
                  const d = new Date();
                  d.setMonth(d.getMonth() - 11 + i, 1);
                  return date(d.toISOString(), { month: "short" });
                })
          ).map((s, i) => (
            <span key={i}>{s}</span>
          ))}
        </div>
      </div>
    </div>
  );
}
function Calendar({
  monthOffset,
  setMonthOffset,
  events,
  demo,
}: {
  monthOffset: number;
  setMonthOffset: (v: number) => void;
  events: Event[];
  demo: boolean;
}) {
  const base = new Date(demo ? "2026-09-10T12:00:00+03:30" : Date.now());
  base.setDate(base.getDate() + monthOffset * 30);
  const getDay = (d: Date) =>
    Number(
      new Intl.DateTimeFormat("en-u-ca-persian", {
        day: "numeric",
        timeZone: "Asia/Tehran",
      }).format(d),
    );
  while (getDay(base) !== 1) base.setDate(base.getDate() - 1);
  const month = base.getTime();
  const days: Date[] = [];
  do {
    days.push(new Date(base));
    base.setDate(base.getDate() + 1);
  } while (getDay(base) !== 1 && days.length < 32);
  const blanks = (days[0].getDay() + 1) % 7;
  const today = demo ? "2026-09-10" : new Date().toISOString().slice(0, 10);
  return (
    <>
      <div className="panel-heading">
        <h2>
          {date(new Date(month).toISOString(), {
            month: "long",
            year: "numeric",
          })}
        </h2>
        <div className="calendar-arrows">
          <button
            aria-label="ماه قبل"
            onClick={() => setMonthOffset(monthOffset - 1)}
          >
            <ChevronRight size={16} />
          </button>
          <button
            aria-label="ماه بعد"
            onClick={() => setMonthOffset(monthOffset + 1)}
          >
            <ChevronLeft size={16} />
          </button>
        </div>
      </div>
      <div className="calendar-grid">
        {["ش", "ی", "د", "س", "چ", "پ", "ج"].map((d) => (
          <span className="weekday" key={d}>
            {d}
          </span>
        ))}
        {Array.from({ length: blanks }, (_, i) => (
          <span key={"blank" + i} />
        ))}
        {days.map((d) => {
          const iso = d.toISOString().slice(0, 10),
            event = events.some((e) => e.starts_at.slice(0, 10) === iso);
          return (
            <span
              key={iso}
              className={`calendar-day ${iso === today ? "today-selected" : ""} ${event ? "has-event" : ""}`}
            >
              {number(getDay(d))}
            </span>
          );
        })}
      </div>
      <div className="calendar-caption">
        <span className="legend-dot green-dot" />
        رویدادهای برنامه‌ریزی‌شده
      </div>
    </>
  );
}
function OrganizationSetup({
  onCreated,
}: {
  onCreated: (id: string, name: string) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  return (
    <section className="panel setup-panel">
      <h2>اولین مجموعه خود را بسازید</h2>
      <p>برای شروع مدیریت سالن‌ها، نام مجموعه را وارد کنید.</p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          const name = String(new FormData(e.currentTarget).get("name"));
          try {
            const { data, error } = await supabase!.rpc("create_organization", {
              org_name: name,
            });
            if (error) throw error;
            await onCreated(data, name);
          } catch {
            setError("ساخت مجموعه انجام نشد. اتصال را بررسی کنید.");
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          نام مجموعه
          <input name="name" required minLength={2} maxLength={120} />
        </label>
        <button className="primary" disabled={busy}>
          {busy ? "در حال ساخت…" : "ساخت مجموعه"}
        </button>
        {error && <p role="alert">{error}</p>}
      </form>
    </section>
  );
}
