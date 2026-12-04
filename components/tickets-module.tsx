"use client";

import { useMemo, useRef, useState } from "react";
import {
  Check,
  Copy,
  CreditCard,
  QrCode,
  Ticket as TicketIcon,
  UserRound,
} from "lucide-react";
import { TicketDocument } from "./ticket-document";
import { number, date } from "@/lib/format";
import { dataError } from "@/lib/errors";
import { purchaseTickets } from "@/lib/repository";
import type { Event, Role, Ticket as TicketRow, TicketType } from "@/lib/types";

type Props = {
  customerId?: string;
  initialEventId?: string;
  events: Event[];
  ticketTypes: TicketType[];
  tickets: TicketRow[];
  role: Role;
  onRefresh: () => Promise<void>;
};

export function TicketsModule({
  customerId,
  initialEventId,
  events,
  ticketTypes,
  tickets,
  onRefresh,
}: Props) {
  const published = events.filter(
    (event) =>
      event.status === "published" && new Date(event.starts_at) > new Date(),
  );
  const [eventId, setEventId] = useState(
    initialEventId || published[0]?.id || "",
  );
  const [typeId, setTypeId] = useState("");
  const [historyEventId, setHistoryEventId] = useState("all");
  const [quantity, setQuantity] = useState("1");
  const orderAttempt = useRef<{ signature: string; key: string } | undefined>(
    undefined,
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showToken, setShowToken] = useState<string>();
  const selectedEvent =
    published.find((event) => event.id === eventId) ?? published[0];
  const types = useMemo(
    () => ticketTypes.filter((type) => type.event_id === selectedEvent?.id),
    [ticketTypes, selectedEvent],
  );
  const selectedType = types.find((type) => type.id === typeId) ?? types[0];
  const ownTickets = tickets.filter(
    (ticket) => historyEventId === "all" || ticket.event_id === historyEventId,
  );

  async function buy() {
    if (!selectedEvent || !selectedType || busy) return;
    if (
      !Number.isInteger(Number(quantity)) ||
      Number(quantity) < 1 ||
      Number(quantity) > 10
    ) {
      setError("تعداد بلیت باید یک عدد صحیح بین ۱ تا ۱۰ باشد.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const signature = JSON.stringify([
        selectedEvent.id,
        selectedType.id,
        Number(quantity),
      ]);
      const storageKey = customerId
        ? `e-salon:order:${customerId}:${signature}`
        : "";
      if (orderAttempt.current?.signature !== signature) {
        let saved: string | null = null;
        try {
          if (storageKey) saved = sessionStorage.getItem(storageKey);
        } catch {
          /* memory fallback */
        }
        orderAttempt.current = { signature, key: saved || crypto.randomUUID() };
        try {
          if (storageKey)
            sessionStorage.setItem(storageKey, orderAttempt.current.key);
        } catch {
          /* memory fallback */
        }
      }
      const result = await purchaseTickets(
        selectedEvent.id,
        selectedType.id,
        Number(quantity),
        orderAttempt.current.key,
      );
      try {
        if (storageKey) sessionStorage.removeItem(storageKey);
      } catch {
        /* memory fallback */
      }
      orderAttempt.current = undefined;
      const data = result as {
        status?: string;
        tickets?: Array<{ qr_token?: string }>;
      };
      setNotice(
        data.status === "cancelled"
          ? "سفارش قبلی منقضی یا لغو شده است؛ برای خرید جدید دوباره ثبت سفارش را بزنید."
          : data.status === "awaiting_payment"
            ? "سفارش ثبت شد؛ برای پرداخت به بخش پرداخت و رسیدها بروید."
            : "بلیت صادر شد؛ کد QR را برای ورود نگه دارید.",
      );
      if (data.status === "issued" && data.tickets?.[0]?.qr_token)
        setShowToken(data.tickets[0].qr_token);
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusy(false);
    }
  }

  async function copyToken(token: string) {
    try {
      await navigator.clipboard.writeText(token);
      setNotice("کد بلیت کپی شد.");
    } catch {
      setNotice("کد را به‌صورت دستی کپی کنید.");
    }
  }

  return (
    <div className="feature-stack">
      {(error || notice) && (
        <div className={`inline-${error ? "error" : "success"}`} role="status">
          <span>{error || notice}</span>
          {(error || notice) && (
            <button
              type="button"
              aria-label="بستن پیام"
              onClick={() => {
                setError("");
                setNotice("");
              }}
            >
              ×
            </button>
          )}
        </div>
      )}
      <section className="panel purchase-panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>فروش و صدور بلیت</h2>
            <p>
              سفارش رایگان فوری صادر می‌شود؛ سفارش پولی پس از تأیید پرداخت صادر
              می‌شود.
            </p>
          </div>
          <TicketIcon size={21} />
        </div>
        {!published.length ? (
          <div className="feature-empty">
            <TicketIcon size={34} />
            <p>رویداد منتشرشده‌ای برای فروش وجود ندارد.</p>
          </div>
        ) : (
          <div className="purchase-layout">
            <div className="purchase-form">
              <label>
                رویداد
                <select
                  value={selectedEvent?.id ?? ""}
                  onChange={(e) => {
                    setEventId(e.target.value);
                    setTypeId("");
                  }}
                >
                  {published.map((event) => (
                    <option value={event.id} key={event.id}>
                      {event.title}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                نوع بلیت
                <select
                  value={selectedType?.id ?? ""}
                  onChange={(e) => setTypeId(e.target.value)}
                >
                  {types.map((type) => (
                    <option value={type.id} key={type.id}>
                      {type.name} ·{" "}
                      {type.price ? `${number(type.price)} تومان` : "رایگان"}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                تعداد
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={quantity}
                  onChange={(e) => setQuantity(e.target.value)}
                />
              </label>
              <button
                type="button"
                className="primary purchase-button"
                onClick={() => void buy()}
                disabled={busy || !selectedType}
              >
                {busy ? (
                  "در حال ثبت سفارش…"
                ) : (
                  <>
                    <CreditCard size={17} /> ثبت سفارش
                  </>
                )}
              </button>
            </div>
            <div className="purchase-summary">
              <span className="summary-icon">
                <UserRound size={20} />
              </span>
              <div>
                <strong>{selectedEvent?.title}</strong>
                <p>
                  {selectedEvent
                    ? date(selectedEvent.starts_at, {
                        weekday: "long",
                        day: "numeric",
                        month: "long",
                      })
                    : "—"}
                </p>
                <small>
                  پس از صدور، کد ورود در فهرست پایین نمایش داده می‌شود.
                </small>
              </div>
            </div>
          </div>
        )}
      </section>
      <section className="panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>بلیت‌های ثبت‌شده</h2>
            <p>کد ورود هر بلیت یکتا است و فقط یک‌بار قابل پذیرش است.</p>
          </div>
          <div className="feature-actions">
            <select
              aria-label="فیلتر تاریخچه بلیت"
              value={historyEventId}
              onChange={(e) => setHistoryEventId(e.target.value)}
            >
              <option value="all">همه رویدادها</option>
              {events.map((event) => (
                <option value={event.id} key={event.id}>
                  {event.title}
                </option>
              ))}
            </select>
            <span className="soft-count">{number(ownTickets.length)} بلیت</span>
          </div>
        </div>
        <div className="table-scroll">
          <table className="ticket-table">
            <thead>
              <tr>
                <th>رویداد</th>
                <th>نوع</th>
                <th>وضعیت</th>
                <th>کد ورود</th>
                <th>زمان صدور</th>
              </tr>
            </thead>
            <tbody>
              {ownTickets.map((ticket) => {
                const event = events.find(
                  (item) => item.id === ticket.event_id,
                );
                const type = ticketTypes.find(
                  (item) => item.id === ticket.ticket_type_id,
                );
                return (
                  <tr key={ticket.id}>
                    <td>{event?.title ?? "—"}</td>
                    <td>{type?.name ?? "—"}</td>
                    <td>
                      <span
                        className={`status ${ticket.status === "issued" ? "published" : ticket.status === "reserved" ? "draft" : "cancelled"}`}
                      >
                        {ticket.status === "issued"
                          ? "صادرشده"
                          : ticket.status === "reserved"
                            ? "در انتظار پرداخت"
                            : "لغوشده"}
                      </span>
                    </td>
                    <td>
                      {ticket.status === "issued" ? (
                        <div className="qr-token">
                          <QrCode size={16} />
                          <code dir="ltr">
                            {showToken === ticket.qr_token
                              ? ticket.qr_token
                              : `${ticket.qr_token.slice(0, 8)}…`}
                          </code>
                          <button
                            type="button"
                            onClick={() => {
                              setShowToken(ticket.qr_token);
                              void copyToken(ticket.qr_token);
                            }}
                            aria-label="کپی کد"
                          >
                            <Copy size={14} />
                          </button>
                        </div>
                      ) : (
                        "پس از صدور بلیت"
                      )}
                    </td>
                    <td>
                      {date(ticket.created_at)}
                      <TicketDocument
                        ticket={ticket}
                        event={event}
                        type={type}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!ownTickets.length && (
            <div className="feature-empty">
              <TicketIcon size={30} />
              <p>هنوز بلیتی برای این حساب ثبت نشده است.</p>
            </div>
          )}
        </div>
      </section>
      {showToken && (
        <div className="qr-callout">
          <QrCode size={34} />
          <div>
            <strong>کد ورود آماده است</strong>
            <p dir="ltr">{showToken}</p>
          </div>
          <button
            type="button"
            className="secondary"
            onClick={() => void copyToken(showToken)}
          >
            <Copy size={15} /> کپی
          </button>
          <button
            type="button"
            className="icon-button"
            onClick={() => setShowToken(undefined)}
            aria-label="بستن"
          >
            <Check size={17} />
          </button>
        </div>
      )}
    </div>
  );
}
