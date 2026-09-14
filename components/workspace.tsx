"use client";
import { useEffect, useRef, useState } from "react";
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
  Check,
  LogOut,
  CircleHelp,
  Clock3,
  LoaderCircle,
} from "lucide-react";
import * as Dialog from "@radix-ui/react-dialog";
import { supabase } from "@/lib/supabase";
import { number, date, dateKey } from "@/lib/format";
import type { Venue, Event, VenueInput } from "@/lib/types";
import {
  persistVenue,
  removeVenue,
  createBlock,
  removeBlock,
} from "@/lib/repository";
import { dataError } from "@/lib/errors";
import { useWorkspaceData } from "./use-workspace-data";
import { VenueDialog } from "./venue-dialog";
import { EventsModule } from "./events-module";
import { TicketsModule } from "./tickets-module";
import { AttendanceModule } from "./attendance-module";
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
  const workspace = useWorkspaceData();
  const {
    organization,
    organizations,
    status,
    profileName,
    data,
    error,
    loading,
    refresh,
    initialize,
    selectOrganization,
    setData,
  } = workspace;
  const { venues, events, bookings, blocks, ticketTypes, tickets, attendance, metrics } = data;
  const org = organization?.id ?? "",
    orgName = organization?.name ?? "سازمان من",
    role = organization?.role ?? "customer";
  const [view, setView] = useState<View>(initialView),
    [mobile, setMobile] = useState(false),
    [query, setQuery] = useState(""),
    [filter, setFilter] = useState("all"),
    [dialog, setDialog] = useState(false),
    [editing, setEditing] = useState<Venue>(),
    [toast, setToast] = useState(""),
    [notice, setNotice] = useState(false),
    [calendarVenue, setCalendarVenue] = useState<Venue>(),
    [monthOffset, setMonthOffset] = useState(0),
    [range, setRange] = useState("month"),
    [deleting, setDeleting] = useState<Venue>(),
    [mutationError, setMutationError] = useState(""),
    [mutating, setMutating] = useState(false),
    [availabilityError, setAvailabilityError] = useState("");
  const contextKey = org + ":" + workspace.userId;
  const currentContext = useRef(contextKey);
  currentContext.current = contextKey;
  const canManage =
    !!org &&
    !loading &&
    !error &&
    (role === "venue_owner" || role === "super_admin");
  useEffect(() => {
    setDialog(false);
    setEditing(undefined);
    setCalendarVenue(undefined);
    setDeleting(undefined);
    setMutationError("");
    setAvailabilityError("");
    setToast("");
  }, [org, status]);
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
  async function saveVenue(input: VenueInput) {
    const targetOrg = org;
    const targetContext = contextKey;
    try {
      const saved = await persistVenue(targetOrg, input, editing);
      if (currentContext.current !== targetContext) return;
      setData((current) => ({
        ...current,
        venues: editing
          ? current.venues.map((v) => (v.id === saved.id ? saved : v))
          : [...current.venues, saved],
      }));
      setToast("اطلاعات سالن ذخیره شد.");
      void refresh(targetOrg);
    } catch (e) {
      throw new Error(dataError(e));
    }
  }
  async function deleteVenue() {
    if (!deleting || mutating) return;
    const targetOrg = org;
    const targetContext = contextKey;
    setMutating(true);
    setMutationError("");
    try {
      await removeVenue(targetOrg, deleting);
      if (currentContext.current !== targetContext) return;
      setDeleting(undefined);
      setToast("سالن حذف شد.");
      void refresh(targetOrg);
    } catch (e) {
      if (currentContext.current === targetContext)
        setMutationError(dataError(e));
    } finally {
      setMutating(false);
    }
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
  if (status === "unconfigured")
    return (
      <main className="loading">
        <Building2 size={40} />
        <h1>اتصال پایگاه داده تنظیم نشده است</h1>
        <p>
          برای استفاده از فضای کاری، آدرس و کلید عمومی Supabase را در تنظیمات
          پروژه وارد کنید.
        </p>
        <p className="muted">
          پس از تنظیم اتصال و اجرای migrationها، برنامه را دوباره اجرا کنید.
        </p>
      </main>
    );
  if (status === "loading")
    return (
      <main className="loading" role="status">
        <LoaderCircle className="animate-spin" />
        در حال بارگذاری فضای کاری…
      </main>
    );
  if (status === "error")
    return (
      <main className="loading">
        <p className="error" role="alert">
          {error}
        </p>
        <button className="primary" onClick={() => void initialize()}>
          تلاش دوباره
        </button>
      </main>
    );
  if (status === "signed-out")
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
        <div className="organization">
          <span className="org-avatar">{orgName.slice(0, 1)}</span>
          <label style={{ flex: 1 }}>
            فضای کاری سازمانی
            <select
              aria-label="انتخاب سازمان"
              value={org}
              disabled={loading || mutating || dialog}
              onChange={(e) => {
                const next = organizations.find((o) => o.id === e.target.value);
                if (next) void selectOrganization(next);
              }}
              style={{
                display: "block",
                width: "100%",
                background: "transparent",
                marginTop: 4,
              }}
            >
              {organizations.map((o) => (
                <option value={o.id} key={o.id}>
                  {o.name}
                </option>
              ))}
              {!org && <option value="">سازمان من</option>}
            </select>
          </label>
        </div>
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
            <div className="avatar">{profileName.slice(0, 2)}</div>
            <span>
              {profileName}
              <small>
                {role === "venue_owner"
                  ? "مالک سالن"
                  : role === "super_admin"
                    ? "مدیر کل"
                    : "عضو سازمان"}
              </small>
            </span>
            <button
              aria-label="خروج"
              onClick={async () => {
                const result = await supabase!.auth.signOut();
                if (result.error) setToast("خروج انجام نشد. دوباره تلاش کنید.");
              }}
            >
              <LogOut size={18} />
            </button>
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
              {date(new Date().toISOString(), {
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
            <span className="avatar small">{profileName.slice(0, 2)}</span>
          </div>
        </header>
        <main id="main" className="content">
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
                  <button
                    className="secondary"
                    onClick={exportReport}
                    disabled={!org || loading || !!error}
                  >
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
          {error ? (
            <section className="panel empty-state">
              <p className="error" role="alert">
                {error}
              </p>
              <button className="primary" onClick={() => void refresh()}>
                تلاش دوباره
              </button>
            </section>
          ) : loading ? (
            <section
              className="panel empty-state"
              role="status"
              aria-busy="true"
            >
              <LoaderCircle className="animate-spin" />
              در حال دریافت اطلاعات…
            </section>
          ) : !org ? (
            <OrganizationSetup
              onCreated={async () => {
                await initialize();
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
                        caption: "رویداد برگزارشده",
                        color: "green",
                      },
                      {
                        label: "رزروهای ثبت‌شده",
                        value: metrics.bookings,
                        icon: Ticket,
                        caption: "رزرو سالن و رویداد",
                        color: "blue",
                      },
                      {
                        label: "درآمد کل",
                        value: metrics.revenue,
                        icon: CreditCard,
                        caption: "تومان",
                        color: "orange",
                      },
                      {
                        label: "حضور شرکت‌کنندگان",
                        value: metrics.attendance,
                        icon: Users,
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
                          <span>{s.caption}</span>
                        </div>
                      </section>
                    ))}
                  </div>
                  <div className="analytics-grid">
                    <section className="panel revenue-panel">
                      <div className="panel-heading">
                        <div>
                          <h2>روند درآمد</h2>
                          <p>درآمد ۱۲ ماه اخیر (ماه‌های میلادی)</p>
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
                        <b>
                          {number(metrics.series.reduce((a, b) => a + b, 0))}
                        </b>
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
                        months={metrics.seriesMonths}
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
                            "--percentage": `${metrics.issuedTickets ? Math.min(100, Math.round((metrics.attendance / metrics.issuedTickets) * 100)) : 0}%`,
                          } as React.CSSProperties
                        }
                      >
                        <div>
                          <strong>
                            {number(
                              metrics.issuedTickets
                                ? Math.round(
                                    (metrics.attendance /
                                      metrics.issuedTickets) *
                                      100,
                                  )
                                : 0,
                            )}
                            ٪
                          </strong>
                          <span>نرخ مشارکت</span>
                        </div>
                      </div>
                      <p>
                        از مجموع {number(metrics.issuedTickets)} بلیت صادرشده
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
                          ورود ثبت‌نشده
                        </span>
                        <b>
                          {number(
                            Math.max(
                              0,
                              metrics.issuedTickets - metrics.attendance,
                            ),
                          )}
                        </b>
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
                      <EventTable
                        events={events
                          .filter(
                            (e) =>
                              e.status === "published" &&
                              Date.parse(e.ends_at) >= Date.now(),
                          )
                          .slice(0, 4)}
                        venues={venues}
                      />
                    </section>
                    <section className="panel calendar-panel">
                      <Calendar
                        monthOffset={monthOffset}
                        setMonthOffset={setMonthOffset}
                        events={events}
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
                            {canManage && (
                              <button
                                className="text-button"
                                onClick={() => {
                                  setDeleting(v);
                                  setMutationError("");
                                }}
                              >
                                حذف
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
                <EventsModule
                  organizationId={org}
                  events={events}
                  venues={venues}
                  ticketTypes={ticketTypes}
                  tickets={tickets}
                  role={role}
                  onRefresh={() => refresh(org)}
                />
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
              {view === "tickets" && (
                <TicketsModule
                  events={events}
                  ticketTypes={ticketTypes}
                  tickets={tickets}
                  role={role}
                  onRefresh={() => refresh(org)}
                />
              )}
              {view === "attendance" && (
                <AttendanceModule
                  events={events}
                  ticketTypes={ticketTypes}
                  tickets={tickets}
                  attendance={attendance}
                  role={role}
                  onRefresh={() => refresh(org)}
                />
              )}
              {view === "settings" && (
                <section className="panel settings-panel">
                  <h2>اطلاعات فضای کاری</h2>
                  <dl>
                    <dt>نام مجموعه</dt>
                    <dd>{orgName}</dd>
                    <dt>محیط</dt>
                    <dd>متصل به Supabase</dd>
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
              {view === "payments" && (
                <Empty
                  text="اتصال درگاه پرداخت و تأیید تراکنش در فاز بعدی تکمیل می‌شود. سفارش‌های پولی در این فاز به‌صورت در انتظار پرداخت ثبت می‌شوند."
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
                اعلان جدیدی ندارید. برای مدیریت سالن‌ها از منوی فضای کاری
                استفاده کنید.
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
                    {canManage && (
                      <button
                        type="button"
                        className="text-button"
                        disabled={mutating}
                        onClick={async () => {
                          setMutating(true);
                          setAvailabilityError("");
                          const target = org;
                          const targetContext = contextKey;
                          try {
                            await removeBlock(target, b.id);
                            if (currentContext.current === targetContext)
                              void refresh(target);
                          } catch (e) {
                            setAvailabilityError(dataError(e));
                          } finally {
                            setMutating(false);
                          }
                        }}
                      >
                        آزاد کردن
                      </button>
                    )}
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
                  if (mutating) return;
                  const targetOrg = org;
                  const targetContext = contextKey;
                  setMutating(true);
                  setAvailabilityError("");
                  try {
                    await createBlock(
                      targetOrg,
                      value.venue_id,
                      starts_at,
                      ends_at,
                    );
                    if (currentContext.current !== targetContext) return;
                    void refresh(targetOrg);
                  } catch (error) {
                    setAvailabilityError(dataError(error));
                    return;
                  } finally {
                    setMutating(false);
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
                {availabilityError && (
                  <p className="error" role="alert">
                    {availabilityError}
                  </p>
                )}
                <button className="primary" disabled={mutating}>
                  {mutating ? "در حال ثبت…" : "مسدود کردن بازه"}
                </button>
              </form>
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
      <Dialog.Root
        open={!!deleting}
        onOpenChange={(v) => {
          if (!v && !mutating) setDeleting(undefined);
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="dialog-overlay" />
          <Dialog.Content className="dialog-content" dir="rtl">
            <Dialog.Title>حذف {deleting?.name}</Dialog.Title>
            <Dialog.Description>
              حذف سالن قابل بازگشت نیست. سالن دارای رزرو یا سابقه حذف نمی‌شود؛
              می‌توانید آن را غیرفعال کنید.
            </Dialog.Description>
            {mutationError && (
              <p role="alert" className="error">
                {mutationError}
              </p>
            )}
            <div className="dialog-actions">
              <button
                className="primary"
                disabled={mutating}
                onClick={() => void deleteVenue()}
              >
                {mutating ? "در حال حذف…" : "حذف سالن"}
              </button>
              <Dialog.Close className="secondary" disabled={mutating}>
                انصراف
              </Dialog.Close>
            </div>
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
function RevenueChart({
  values,
  months,
}: {
  values: number[];
  months: string[];
}) {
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
                title={`${number(v)} تومان`}
              />
            </div>
          ))}
        </div>
        <div className="chart-labels">
          {(values.length === 4
            ? [0, 1, 2, 3].map(
                (i) =>
                  date(months[i * 3], { month: "short", calendar: "gregory" }) +
                  " – " +
                  date(months[i * 3 + 2], {
                    month: "short",
                    calendar: "gregory",
                  }),
              )
            : months.map((m) =>
                date(m, { month: "short", calendar: "gregory" }),
              )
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
}: {
  monthOffset: number;
  setMonthOffset: (v: number) => void;
  events: Event[];
}) {
  const base = new Date(dateKey(new Date()) + "T12:00:00+03:30");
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
  const today = dateKey(new Date());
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
          const iso = dateKey(d),
            event = events.some((e) => dateKey(e.starts_at) === iso);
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
