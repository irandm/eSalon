"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import {
  CalendarDays,
  Check,
  ChevronDown,
  CircleAlert,
  Pencil,
  Plus,
  Ticket,
  Trash2,
  X,
} from "lucide-react";
import { date, number } from "@/lib/format";
import {
  cancelEvent,
  createTicketType,
  persistEvent,
  removeTicketType,
} from "@/lib/repository";
import { dataError } from "@/lib/errors";
import type {
  Event,
  EventInput,
  Role,
  Ticket as TicketRow,
  TicketKind,
  TicketType,
  Venue,
} from "@/lib/types";

type Props = {
  organizationId: string;
  events: Event[];
  venues: Venue[];
  ticketTypes: TicketType[];
  tickets: TicketRow[];
  role: Role;
  onRefresh: () => Promise<void>;
};

type EventDraft = {
  title: string;
  description: string;
  starts_at: string;
  ends_at: string;
  capacity: string;
  status: Event["status"];
  venue_id: string;
};

type TicketDraft = {
  name: string;
  kind: TicketKind;
  price: string;
  capacity: string;
};

const blankEvent = (venueId = ""): EventDraft => ({
  title: "",
  description: "",
  starts_at: "",
  ends_at: "",
  capacity: "",
  status: "draft",
  venue_id: venueId,
});

const blankTicket = (): TicketDraft => ({
  name: "",
  kind: "free",
  price: "0",
  capacity: "",
});

function localInput(value?: string) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  const offset = d.getTimezoneOffset() * 60_000;
  return new Date(d.getTime() - offset).toISOString().slice(0, 16);
}

function toIso(value: string) {
  return new Date(value).toISOString();
}

export function EventsModule({
  organizationId,
  events,
  venues,
  ticketTypes,
  tickets,
  role,
  onRefresh,
}: Props) {
  const canManage = role === "venue_owner" || role === "event_manager" || role === "super_admin";
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string>();
  const [editing, setEditing] = useState<Event>();
  const [draft, setDraft] = useState<EventDraft>(() => blankEvent(venues[0]?.id));
  const [ticketDraft, setTicketDraft] = useState<TicketDraft>(blankTicket);
  const [formOpen, setFormOpen] = useState(false);
  const [ticketOpen, setTicketOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const filtered = useMemo(
    () => events.filter((event) => event.title.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())),
    [events, query],
  );
  const selected = events.find((event) => event.id === selectedId);
  const selectedTypes = ticketTypes.filter((type) => type.event_id === selected?.id);

  function openCreate() {
    setEditing(undefined);
    setDraft(blankEvent(venues[0]?.id));
    setError("");
    setFormOpen(true);
  }

  function openEdit(event: Event) {
    setEditing(event);
    setDraft({
      title: event.title,
      description: event.description,
      starts_at: localInput(event.starts_at),
      ends_at: localInput(event.ends_at),
      capacity: String(event.capacity),
      status: event.status,
      venue_id: event.venue_id,
    });
    setError("");
    setFormOpen(true);
  }

  async function saveEvent() {
    setBusy(true);
    setError("");
    try {
      const input: EventInput = {
        title: draft.title,
        description: draft.description,
        starts_at: toIso(draft.starts_at),
        ends_at: toIso(draft.ends_at),
        capacity: Number(draft.capacity),
        status: draft.status,
        venue_id: draft.venue_id,
      };
      await persistEvent(organizationId, input, editing);
      setFormOpen(false);
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusy(false);
    }
  }

  async function archiveEvent(event: Event) {
    if (!window.confirm(`رویداد «${event.title}» لغو شود؟`)) return;
    setBusy(true);
    setError("");
    try {
      await cancelEvent(organizationId, event.id);
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveTicketType() {
    if (!selected) return;
    setBusy(true);
    setError("");
    try {
      await createTicketType(selected.id, {
        name: ticketDraft.name,
        kind: ticketDraft.kind,
        price: ticketDraft.kind === "free" ? 0 : Number(ticketDraft.price),
        capacity: Number(ticketDraft.capacity),
      });
      setTicketDraft(blankTicket());
      setTicketOpen(false);
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusy(false);
    }
  }

  async function deleteTicketType(type: TicketType) {
    if (!window.confirm(`نوع بلیت «${type.name}» حذف شود؟`)) return;
    setBusy(true);
    setError("");
    try {
      await removeTicketType(type.id);
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="feature-stack">
      {error && (
        <div className="inline-error" role="alert">
          <CircleAlert size={17} />
          <span>{error}</span>
          <button type="button" aria-label="بستن خطا" onClick={() => setError("")}>
            <X size={16} />
          </button>
        </div>
      )}
      <section className="panel feature-panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>رویدادها و برنامه‌ریزی</h2>
            <p>تقویم برگزاری، ظرفیت و وضعیت انتشار را یکجا کنترل کنید.</p>
          </div>
          <div className="feature-actions">
            <label className="search-field">
              <CalendarDays size={16} />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="جستجوی رویداد" />
            </label>
            {canManage && (
              <button type="button" className="primary" onClick={openCreate} disabled={!venues.length || busy}>
                <Plus size={17} /> رویداد جدید
              </button>
            )}
          </div>
        </div>
        {!venues.length && <p className="feature-hint">برای ساخت رویداد ابتدا حداقل یک سالن فعال بسازید.</p>}
        <div className="event-list">
          {filtered.map((event) => {
            const venue = venues.find((item) => item.id === event.venue_id);
            const typeCount = ticketTypes.filter((item) => item.event_id === event.id).length;
            return (
              <article className={`event-row ${selectedId === event.id ? "selected" : ""}`} key={event.id}>
                <div className="event-main">
                  <span className="event-badge"><CalendarDays size={18} /></span>
                  <div>
                    <h3>{event.title}</h3>
                    <p>{venue?.name ?? "سالن حذف‌شده"} · {date(event.starts_at, { weekday: "short", day: "numeric", month: "long" })}</p>
                  </div>
                </div>
                <div className="event-facts">
                  <span><b>{number(event.capacity)}</b> نفر</span>
                  <span><b>{number(typeCount)}</b> نوع بلیت</span>
                  <span className={`status ${event.status}`}>
                    {event.status === "published" ? "منتشرشده" : event.status === "cancelled" ? "لغوشده" : "پیش‌نویس"}
                  </span>
                </div>
                <div className="event-row-actions">
                  {event.status === "published" && (
                    <Link className="secondary compact" href={`/listing/?kind=event&id=${event.id}`}>
                      صفحهٔ عمومی
                    </Link>
                  )}
                  <button type="button" className="secondary compact" onClick={() => setSelectedId(selectedId === event.id ? undefined : event.id)}>
                    <Ticket size={15} /> بلیت‌ها <ChevronDown size={14} />
                  </button>
                  {canManage && event.status !== "cancelled" && (
                    <>
                      <button type="button" className="icon-button" aria-label="ویرایش رویداد" onClick={() => openEdit(event)}><Pencil size={16} /></button>
                      <button type="button" className="icon-button danger-button" aria-label="لغو رویداد" onClick={() => void archiveEvent(event)}><Trash2 size={16} /></button>
                    </>
                  )}
                </div>
              </article>
            );
          })}
          {!filtered.length && <div className="feature-empty"><CalendarDays size={32} /><p>هنوز رویدادی با این مشخصات ثبت نشده است.</p></div>}
        </div>
      </section>
      {selected && (
        <section className="panel ticket-types-panel">
          <div className="panel-heading feature-heading">
            <div>
              <h2>انواع بلیت «{selected.title}»</h2>
              <p>ظرفیت هر نوع بلیت مستقل کنترل می‌شود و مجموع از ظرفیت رویداد بیشتر نمی‌شود.</p>
            </div>
            {canManage && <button type="button" className="secondary" onClick={() => { setTicketDraft(blankTicket()); setTicketOpen(true); }}><Plus size={16} /> نوع بلیت جدید</button>}
          </div>
          <div className="ticket-type-grid">
            {selectedTypes.map((type) => {
              const sold = tickets.filter((ticket) => ticket.ticket_type_id === type.id && ticket.status !== "cancelled").length;
              return (
                <div className="ticket-type-card" key={type.id}>
                  <div className="ticket-type-top"><span className={`ticket-kind ${type.kind}`}>{type.kind === "free" ? "رایگان" : type.kind === "vip" ? "ویژه" : "پولی"}</span><Ticket size={17} /></div>
                  <h3>{type.name}</h3>
                  <strong>{type.price ? `${number(type.price)} تومان` : "بدون هزینه"}</strong>
                  <div className="ticket-progress"><span style={{ width: `${Math.min(100, Math.round((sold / type.capacity) * 100))}%` }} /></div>
                  <p>{number(sold)} فروخته‌شده از {number(type.capacity)} ظرفیت</p>
                  {canManage && !sold && <button type="button" className="text-button danger-text" onClick={() => void deleteTicketType(type)} disabled={busy}><Trash2 size={14} /> حذف نوع بلیت</button>}
                </div>
              );
            })}
            {!selectedTypes.length && <div className="feature-empty"><Ticket size={32} /><p>هنوز نوع بلیتی برای این رویداد تعریف نشده است.</p></div>}
          </div>
        </section>
      )}
      {formOpen && (
        <div className="feature-modal" role="dialog" aria-modal="true" aria-label={editing ? "ویرایش رویداد" : "ساخت رویداد"}>
          <div className="feature-modal-card">
            <div className="feature-modal-head"><div><h2>{editing ? "ویرایش رویداد" : "رویداد جدید"}</h2><p>اطلاعات رویداد را دقیق وارد کنید.</p></div><button type="button" className="icon-button" onClick={() => setFormOpen(false)}><X size={19} /></button></div>
            <div className="form-grid">
              <label>عنوان رویداد<input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} maxLength={160} /></label>
              <label>سالن<select value={draft.venue_id} onChange={(e) => setDraft({ ...draft, venue_id: e.target.value })}>{venues.map((venue) => <option key={venue.id} value={venue.id}>{venue.name}</option>)}</select></label>
              <label>شروع<input type="datetime-local" value={draft.starts_at} onChange={(e) => setDraft({ ...draft, starts_at: e.target.value })} /></label>
              <label>پایان<input type="datetime-local" value={draft.ends_at} onChange={(e) => setDraft({ ...draft, ends_at: e.target.value })} /></label>
              <label>ظرفیت<input type="number" min={1} value={draft.capacity} onChange={(e) => setDraft({ ...draft, capacity: e.target.value })} /></label>
              <label>وضعیت<select value={draft.status} onChange={(e) => setDraft({ ...draft, status: e.target.value as Event["status"] })}><option value="draft">پیش‌نویس</option><option value="published">منتشرشده</option><option value="cancelled">لغوشده</option></select></label>
              <label className="full-field">توضیحات<textarea rows={4} value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} maxLength={4000} /></label>
            </div>
            <div className="feature-modal-actions"><button type="button" className="secondary" onClick={() => setFormOpen(false)}>انصراف</button><button type="button" className="primary" onClick={() => void saveEvent()} disabled={busy || !draft.title || !draft.starts_at || !draft.ends_at || !draft.capacity || !draft.venue_id}>{busy ? "در حال ذخیره…" : <><Check size={16} /> ذخیره رویداد</>}</button></div>
          </div>
        </div>
      )}
      {ticketOpen && selected && (
        <div className="feature-modal" role="dialog" aria-modal="true" aria-label="افزودن نوع بلیت">
          <div className="feature-modal-card narrow-modal">
            <div className="feature-modal-head"><div><h2>نوع بلیت جدید</h2><p>برای «{selected.title}»</p></div><button type="button" className="icon-button" onClick={() => setTicketOpen(false)}><X size={19} /></button></div>
            <div className="form-grid">
              <label className="full-field">نام بلیت<input value={ticketDraft.name} onChange={(e) => setTicketDraft({ ...ticketDraft, name: e.target.value })} placeholder="مثلاً ثبت‌نام عمومی" /></label>
              <label>دسته<select value={ticketDraft.kind} onChange={(e) => { const kind = e.target.value as TicketKind; setTicketDraft({ ...ticketDraft, kind, price: kind === "free" ? "0" : ticketDraft.price }); }}><option value="free">رایگان</option><option value="paid">پولی</option><option value="vip">ویژه</option></select></label>
              <label>قیمت (تومان)<input type="number" min={0} disabled={ticketDraft.kind === "free"} value={ticketDraft.price} onChange={(e) => setTicketDraft({ ...ticketDraft, price: e.target.value })} /></label>
              <label>ظرفیت<input type="number" min={1} value={ticketDraft.capacity} onChange={(e) => setTicketDraft({ ...ticketDraft, capacity: e.target.value })} /></label>
            </div>
            <div className="feature-modal-actions"><button type="button" className="secondary" onClick={() => setTicketOpen(false)}>انصراف</button><button type="button" className="primary" onClick={() => void saveTicketType()} disabled={busy || !ticketDraft.name || !ticketDraft.capacity}>{busy ? "در حال ذخیره…" : "ذخیره نوع بلیت"}</button></div>
          </div>
        </div>
      )}
    </div>
  );
}
