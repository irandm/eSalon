"use client";

import { useMemo, useState } from "react";
import {
  CalendarRange,
  Check,
  CircleAlert,
  ClipboardList,
  LoaderCircle,
  Package,
  Pencil,
  Plus,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { date, number } from "@/lib/format";
import { dataError } from "@/lib/errors";
import {
  changeBookingStatus,
  createVenueRental,
  removeEquipment,
  saveEquipment,
} from "@/lib/repository";
import type {
  Booking,
  BookingEquipment,
  Equipment,
  Event,
  Role,
  Venue,
} from "@/lib/types";

type Props = {
  initialVenueId?: string;
  organizationId: string;
  venues: Venue[];
  events: Event[];
  bookings: Booking[];
  equipment: Equipment[];
  bookingEquipment: BookingEquipment[];
  rentalReady: boolean;
  role: Role;
  onRefresh: () => Promise<void>;
};

type EquipmentDraft = {
  name: string;
  category: string;
  quantity: string;
  unit_price: string;
  details: string;
};

const blankEquipment = (): EquipmentDraft => ({
  name: "",
  category: "صوتی",
  quantity: "1",
  unit_price: "0",
  details: "",
});

function toIso(value: string) {
  return new Date(value).toISOString();
}

function statusLabel(status: string) {
  if (status === "confirmed") return "تأییدشده";
  if (status === "cancelled") return "لغوشده / منقضی";
  return "در انتظار تأیید";
}

export function RentalModule({
  organizationId,
  initialVenueId,
  venues,
  events,
  bookings,
  equipment,
  bookingEquipment,
  rentalReady,
  role,
  onRefresh,
}: Props) {
  const canManage =
    role === "venue_owner" ||
    role === "event_manager" ||
    role === "super_admin";
  const canManageEquipment = role === "venue_owner" || role === "super_admin";
  const [venueId, setVenueId] = useState(initialVenueId || venues[0]?.id || "");
  const [eventId, setEventId] = useState("");
  const [startsAt, setStartsAt] = useState("");
  const [endsAt, setEndsAt] = useState("");
  const [note, setNote] = useState("");
  const [quantities, setQuantities] = useState<Record<string, number>>({});
  const [inventoryVenueId, setInventoryVenueId] = useState(venues[0]?.id ?? "");
  const [equipmentDraft, setEquipmentDraft] =
    useState<EquipmentDraft>(blankEquipment);
  const [editingEquipment, setEditingEquipment] = useState<Equipment>();
  const [equipmentOpen, setEquipmentOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [busyBooking, setBusyBooking] = useState<string>();
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const selectedVenue = venues.find((venue) => venue.id === venueId);
  const activeEquipment = useMemo(
    () => equipment.filter((item) => item.venue_id === venueId && item.active),
    [equipment, venueId],
  );
  const inventory = useMemo(
    () => equipment.filter((item) => item.venue_id === inventoryVenueId),
    [equipment, inventoryVenueId],
  );
  const venueEvents = useMemo(
    () =>
      events.filter(
        (event) => event.venue_id === venueId && event.status !== "cancelled",
      ),
    [events, venueId],
  );
  const totalEquipment = activeEquipment.reduce(
    (sum, item) => sum + (quantities[item.id] ?? 0) * item.unit_price,
    0,
  );
  const totalEstimate = (selectedVenue?.price ?? 0) + totalEquipment;

  function resetMessage() {
    setError("");
    setSuccess("");
  }

  function setVenue(next: string) {
    setVenueId(next);
    setEventId("");
    setQuantities({});
    resetMessage();
  }

  async function submitRental() {
    if (busy || !venueId || !startsAt || !endsAt) return;
    setBusy(true);
    resetMessage();
    try {
      const result = await createVenueRental({
        venueId,
        eventId: canManage ? eventId || undefined : undefined,
        startsAt: toIso(startsAt),
        endsAt: toIso(endsAt),
        note,
        equipment: Object.entries(quantities)
          .filter(([, quantity]) => quantity > 0)
          .map(([equipment_id, quantity]) => ({ equipment_id, quantity })),
      });
      const total =
        typeof result === "object" && result && "totalAmount" in result
          ? Number((result as { totalAmount: number }).totalAmount)
          : totalEstimate;
      setSuccess(
        `درخواست رزرو ثبت شد؛ مبلغ برآوردی ${number(total)} تومان است.`,
      );
      setStartsAt("");
      setEndsAt("");
      setNote("");
      setQuantities({});
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusy(false);
    }
  }

  function openEquipment(item?: Equipment) {
    setEditingEquipment(item);
    setEquipmentDraft(
      item
        ? {
            name: item.name,
            category: item.category,
            quantity: String(item.quantity),
            unit_price: String(item.unit_price),
            details: item.details,
          }
        : blankEquipment(),
    );
    resetMessage();
    setEquipmentOpen(true);
  }

  async function submitEquipment() {
    if (!inventoryVenueId) return;
    setBusy(true);
    resetMessage();
    try {
      await saveEquipment(
        inventoryVenueId,
        {
          name: equipmentDraft.name,
          category: equipmentDraft.category,
          quantity: Number(equipmentDraft.quantity),
          unit_price: Number(equipmentDraft.unit_price),
          details: equipmentDraft.details,
          active: editingEquipment?.active ?? true,
        },
        editingEquipment,
      );
      setEquipmentOpen(false);
      setSuccess("تجهیزات سالن ذخیره شد.");
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusy(false);
    }
  }

  async function archiveEquipment(item: Equipment) {
    if (!window.confirm(`«${item.name}» از فهرست تجهیزات فعال خارج شود؟`))
      return;
    setBusy(true);
    resetMessage();
    try {
      await removeEquipment(item.id);
      setSuccess("تجهیزات غیرفعال شد.");
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusy(false);
    }
  }

  async function updateBooking(
    booking: Booking,
    status: "confirmed" | "cancelled",
  ) {
    setBusyBooking(booking.id);
    resetMessage();
    try {
      await changeBookingStatus(booking.id, status);
      setSuccess(
        status === "confirmed" ? "درخواست رزرو تأیید شد." : "رزرو لغو شد.",
      );
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusyBooking(undefined);
    }
  }

  return (
    <div className="feature-stack rental-stack">
      {!rentalReady && (
        <div className="inline-error" role="status">
          <CircleAlert size={17} />
          <span>
            ماژول اجاره هنوز روی پایگاه داده فعال نشده است. فایل
            migration/0004_venue_rentals.sql را در SQL Editor اجرا کنید.
          </span>
        </div>
      )}
      {(error || success) && (
        <div
          className={error ? "inline-error" : "inline-success"}
          role={error ? "alert" : "status"}
        >
          {error ? <CircleAlert size={17} /> : <Check size={17} />}
          <span>{error || success}</span>
          <button type="button" aria-label="بستن پیام" onClick={resetMessage}>
            <X size={16} />
          </button>
        </div>
      )}

      <section className="panel rental-request-panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>اجاره کامل سالن و تجهیزات</h2>
            <p>
              بازه‌ی برگزاری را انتخاب کنید، تجهیزات لازم را اضافه کنید و
              درخواست رزرو بفرستید.
            </p>
          </div>
          <span className="soft-count">
            <ShieldCheck size={14} /> کنترل تداخل و موجودی فعال است
          </span>
        </div>
        <div className="rental-form">
          <label>
            سالن
            <select value={venueId} onChange={(e) => setVenue(e.target.value)}>
              {venues
                .filter((venue) => venue.active)
                .map((venue) => (
                  <option key={venue.id} value={venue.id}>
                    {venue.name} · ظرفیت {number(venue.capacity)} نفر
                  </option>
                ))}
            </select>
          </label>
          {canManage && (
            <label>
              اتصال به رویداد (اختیاری)
              <select
                value={eventId}
                onChange={(e) => setEventId(e.target.value)}
              >
                <option value="">رزرو مستقل از رویداد</option>
                {venueEvents.map((event) => (
                  <option key={event.id} value={event.id}>
                    {event.title}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            شروع رزرو
            <input
              type="datetime-local"
              value={startsAt}
              onChange={(e) => setStartsAt(e.target.value)}
            />
          </label>
          <label>
            پایان رزرو
            <input
              type="datetime-local"
              value={endsAt}
              onChange={(e) => setEndsAt(e.target.value)}
            />
          </label>
          <label className="full-field">
            توضیحات و نیازهای اجرایی
            <textarea
              rows={2}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="مثلاً چیدمان صندلی، پذیرایی یا زمان ورود تیم اجرا"
              maxLength={1200}
            />
          </label>
        </div>
        <div className="rental-equipment-picker">
          <div className="rental-subheading">
            <div>
              <h3>تجهیزات مورد نیاز</h3>
              <p>موجودی بر اساس همین سالن نمایش داده می‌شود.</p>
            </div>
            <Package size={19} />
          </div>
          <div className="equipment-picker-grid">
            {activeEquipment.map((item) => (
              <label className="equipment-picker-card" key={item.id}>
                <span>
                  <b>{item.name}</b>
                  <small>
                    {item.category} · {number(item.quantity)} عدد موجود
                  </small>
                </span>
                <span className="equipment-price">
                  {number(item.unit_price)} تومان
                </span>
                <input
                  type="number"
                  min={0}
                  max={item.quantity}
                  value={quantities[item.id] ?? 0}
                  onChange={(e) =>
                    setQuantities({
                      ...quantities,
                      [item.id]: Math.min(
                        item.quantity,
                        Math.max(0, Number(e.target.value) || 0),
                      ),
                    })
                  }
                  aria-label={`تعداد ${item.name}`}
                />
              </label>
            ))}
            {!activeEquipment.length && (
              <div className="feature-empty compact-empty">
                <Package size={28} />
                <p>برای این سالن هنوز تجهیزاتی تعریف نشده است.</p>
              </div>
            )}
          </div>
        </div>
        <div className="rental-submit-row">
          <div>
            <span>مبلغ پایه سالن</span>
            <b>{number(selectedVenue?.price ?? 0)} تومان</b>
            <small>تجهیزات: {number(totalEquipment)} تومان</small>
          </div>
          <strong className="rental-total">
            جمع برآوردی {number(totalEstimate)} تومان
          </strong>
          <button
            type="button"
            className="primary"
            onClick={() => void submitRental()}
            disabled={!rentalReady || busy || !venueId || !startsAt || !endsAt}
          >
            {busy ? (
              <>
                <LoaderCircle size={16} className="animate-spin" /> در حال ثبت…
              </>
            ) : (
              <>
                <CalendarRange size={16} /> ثبت درخواست رزرو
              </>
            )}
          </button>
        </div>
      </section>

      {canManageEquipment && (
        <section className="panel equipment-inventory-panel">
          <div className="panel-heading feature-heading">
            <div>
              <h2>موجودی تجهیزات سالن‌ها</h2>
              <p>
                تعداد و قیمت اجاره‌ی هر تجهیز در محاسبه‌ی رزرو استفاده می‌شود.
              </p>
            </div>
            <div className="feature-actions">
              <select
                value={inventoryVenueId}
                onChange={(e) => setInventoryVenueId(e.target.value)}
              >
                {venues.map((venue) => (
                  <option key={venue.id} value={venue.id}>
                    {venue.name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="secondary"
                onClick={() => openEquipment()}
                disabled={!rentalReady || !inventoryVenueId}
              >
                <Plus size={16} /> افزودن تجهیز
              </button>
            </div>
          </div>
          <div className="inventory-list">
            {inventory.map((item) => (
              <article
                className={`inventory-row ${!item.active ? "inactive" : ""}`}
                key={item.id}
              >
                <span className="inventory-icon">
                  <Package size={17} />
                </span>
                <div>
                  <b>{item.name}</b>
                  <p>
                    {item.category} · {item.details || "بدون توضیحات"}
                  </p>
                </div>
                <span>{number(item.quantity)} عدد</span>
                <span>{number(item.unit_price)} تومان</span>
                <span
                  className={`status ${item.active ? "published" : "draft"}`}
                >
                  {item.active ? "فعال" : "غیرفعال"}
                </span>
                <div className="inventory-actions">
                  <button
                    type="button"
                    className="icon-button"
                    aria-label="ویرایش تجهیز"
                    onClick={() => openEquipment(item)}
                  >
                    <Pencil size={15} />
                  </button>
                  {item.active && (
                    <button
                      type="button"
                      className="icon-button danger-button"
                      aria-label="غیرفعال‌کردن تجهیز"
                      onClick={() => void archiveEquipment(item)}
                      disabled={busy}
                    >
                      <Trash2 size={15} />
                    </button>
                  )}
                </div>
              </article>
            ))}
            {!inventory.length && (
              <div className="feature-empty">
                <Package size={30} />
                <p>موجودی این سالن خالی است؛ اولین تجهیز را اضافه کنید.</p>
              </div>
            )}
          </div>
        </section>
      )}

      <section className="panel bookings-panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>درخواست‌های اجاره</h2>
            <p>
              درخواست‌های مشتری، رویداد و تجهیزات انتخاب‌شده در اینجا پیگیری
              می‌شود.
            </p>
          </div>
          <span className="soft-count">
            <ClipboardList size={14} /> {number(bookings.length)} درخواست
          </span>
        </div>
        <div className="table-scroll rental-table-scroll">
          <table>
            <thead>
              <tr>
                <th>سالن و بازه</th>
                <th>رویداد</th>
                <th>تجهیزات</th>
                <th>مبلغ</th>
                <th>وضعیت</th>
                <th>عملیات</th>
              </tr>
            </thead>
            <tbody>
              {bookings.map((booking) => {
                const venue = venues.find(
                  (item) => item.id === booking.venue_id,
                );
                const event = events.find(
                  (item) => item.id === booking.event_id,
                );
                const items = bookingEquipment.filter(
                  (item) => item.booking_id === booking.id,
                );
                const equipmentCount = items.reduce(
                  (sum, item) => sum + item.quantity,
                  0,
                );
                const isOwn = role === "customer";
                const canCancel = isOwn && booking.status !== "cancelled";
                const canAct = canManage && booking.status !== "cancelled";
                return (
                  <tr key={booking.id}>
                    <td>
                      <b>{venue?.name ?? "سالن حذف‌شده"}</b>
                      <small>
                        {date(booking.starts_at, {
                          day: "numeric",
                          month: "short",
                        })}{" "}
                        ·{" "}
                        {date(booking.starts_at, {
                          hour: "2-digit",
                          minute: "2-digit",
                        })}{" "}
                        تا{" "}
                        {date(booking.ends_at, {
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                      </small>
                    </td>
                    <td>{event?.title ?? "رزرو مستقل"}</td>
                    <td>{number(equipmentCount)} عدد</td>
                    <td>{number(booking.total_amount ?? 0)} تومان</td>
                    <td>
                      <span
                        className={`status ${booking.status === "confirmed" ? "published" : booking.status === "cancelled" ? "draft" : "pending"}`}
                      >
                        {statusLabel(booking.status)}
                      </span>
                    </td>
                    <td>
                      <div className="booking-actions">
                        {canAct && booking.status === "pending" && (
                          <button
                            type="button"
                            className="text-button"
                            onClick={() =>
                              void updateBooking(booking, "confirmed")
                            }
                            disabled={busyBooking === booking.id}
                          >
                            <Check size={14} /> تأیید
                          </button>
                        )}
                        {(canAct || canCancel) &&
                          booking.status !== "cancelled" && (
                            <button
                              type="button"
                              className="text-button danger-text"
                              onClick={() =>
                                void updateBooking(booking, "cancelled")
                              }
                              disabled={busyBooking === booking.id}
                            >
                              <X size={14} /> لغو
                            </button>
                          )}
                        {busyBooking === booking.id && (
                          <LoaderCircle size={15} className="animate-spin" />
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {!bookings.length && (
          <div className="feature-empty">
            <ClipboardList size={30} />
            <p>هنوز درخواست اجاره‌ای ثبت نشده است.</p>
          </div>
        )}
      </section>

      {equipmentOpen && (
        <div
          className="feature-modal"
          role="dialog"
          aria-modal="true"
          aria-label={editingEquipment ? "ویرایش تجهیز" : "افزودن تجهیز"}
        >
          <div className="feature-modal-card narrow-modal">
            <div className="feature-modal-head">
              <div>
                <h2>{editingEquipment ? "ویرایش تجهیز" : "افزودن تجهیز"}</h2>
                <p>
                  {venues.find((venue) => venue.id === inventoryVenueId)?.name}
                </p>
              </div>
              <button
                type="button"
                className="icon-button"
                onClick={() => setEquipmentOpen(false)}
              >
                <X size={19} />
              </button>
            </div>
            <div className="form-grid">
              <label className="full-field">
                نام تجهیز
                <input
                  value={equipmentDraft.name}
                  onChange={(e) =>
                    setEquipmentDraft({
                      ...equipmentDraft,
                      name: e.target.value,
                    })
                  }
                  placeholder="مثلاً ویدئو پروژکتور"
                />
              </label>
              <label>
                دسته‌بندی
                <input
                  value={equipmentDraft.category}
                  onChange={(e) =>
                    setEquipmentDraft({
                      ...equipmentDraft,
                      category: e.target.value,
                    })
                  }
                  placeholder="صوتی، تصویری…"
                />
              </label>
              <label>
                تعداد
                <input
                  type="number"
                  min={0}
                  value={equipmentDraft.quantity}
                  onChange={(e) =>
                    setEquipmentDraft({
                      ...equipmentDraft,
                      quantity: e.target.value,
                    })
                  }
                />
              </label>
              <label>
                قیمت هر واحد (تومان)
                <input
                  type="number"
                  min={0}
                  value={equipmentDraft.unit_price}
                  onChange={(e) =>
                    setEquipmentDraft({
                      ...equipmentDraft,
                      unit_price: e.target.value,
                    })
                  }
                />
              </label>
              <label className="full-field">
                توضیحات
                <input
                  value={equipmentDraft.details}
                  onChange={(e) =>
                    setEquipmentDraft({
                      ...equipmentDraft,
                      details: e.target.value,
                    })
                  }
                  placeholder="مدل، اپراتور یا شرایط استفاده"
                />
              </label>
            </div>
            <div className="feature-modal-actions">
              <button
                type="button"
                className="secondary"
                onClick={() => setEquipmentOpen(false)}
              >
                انصراف
              </button>
              <button
                type="button"
                className="primary"
                onClick={() => void submitEquipment()}
                disabled={
                  busy ||
                  !equipmentDraft.name ||
                  !equipmentDraft.category ||
                  !equipmentDraft.quantity
                }
              >
                {busy ? (
                  "در حال ذخیره…"
                ) : (
                  <>
                    <Check size={16} /> ذخیره تجهیز
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
