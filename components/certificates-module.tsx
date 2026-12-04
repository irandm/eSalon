"use client";

import { useMemo, useState } from "react";
import {
  Award,
  Check,
  CheckCircle2,
  Copy,
  FileCheck2,
  Search,
  ShieldCheck,
} from "lucide-react";
import { dataError } from "@/lib/errors";
import { date } from "@/lib/format";
import { issueCertificate, verifyCertificate } from "@/lib/repository";
import type {
  Attendance,
  Certificate,
  Event,
  Role,
  Ticket as TicketRow,
  TicketType,
} from "@/lib/types";

type Props = {
  events: Event[];
  ticketTypes: TicketType[];
  tickets: TicketRow[];
  attendance: Attendance[];
  certificates: Certificate[];
  role: Role;
  onRefresh: () => Promise<void>;
};

export function CertificatesModule({
  events,
  ticketTypes,
  tickets,
  attendance,
  certificates,
  role,
  onRefresh,
}: Props) {
  const canIssue =
    role === "venue_owner" ||
    role === "event_manager" ||
    role === "super_admin";
  const [eventId, setEventId] = useState("all");
  const [busy, setBusy] = useState("");
  const [query, setQuery] = useState("");
  const [code, setCode] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [verified, setVerified] = useState<{
    valid?: boolean;
    eventTitle?: string;
    issuedAt?: string;
  }>();

  const attendedTickets = useMemo(
    () =>
      tickets.filter(
        (ticket) =>
          ticket.status === "issued" &&
          (certificates.some((row) => row.ticket_id === ticket.id) ||
            (canIssue &&
              attendance.some((row) => row.ticket_id === ticket.id))) &&
          (eventId === "all" || ticket.event_id === eventId) &&
          (!query ||
            `${ticket.qr_token} ${events.find((event) => event.id === ticket.event_id)?.title ?? ""}`
              .toLocaleLowerCase()
              .includes(query.toLocaleLowerCase())),
      ),
    [tickets, attendance, certificates, canIssue, eventId, query, events],
  );
  const byTicket = useMemo(
    () =>
      new Map(
        certificates.map((certificate) => [certificate.ticket_id, certificate]),
      ),
    [certificates],
  );

  function clearNotice() {
    setMessage("");
    setError("");
  }

  async function issue(ticketId: string) {
    setBusy(ticketId);
    clearNotice();
    try {
      await issueCertificate(ticketId);
      setMessage("گواهی حضور صادر شد.");
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusy("");
    }
  }

  async function checkCode() {
    if (!code.trim()) return;
    if (
      !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
        code.trim(),
      )
    ) {
      clearNotice();
      setVerified(undefined);
      setError("کد اعتبارسنجی باید یک کد کامل ۳۶ کاراکتری باشد.");
      return;
    }
    setBusy("verify");
    clearNotice();
    setVerified(undefined);
    try {
      const result = (await verifyCertificate(code.trim())) as {
        valid?: boolean;
        eventTitle?: string;
        issuedAt?: string;
      };
      setVerified(result);
      setMessage(
        result.valid ? "گواهی معتبر است." : "گواهی با این کد پیدا نشد.",
      );
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusy("");
    }
  }

  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setMessage("کد اعتبارسنجی کپی شد.");
    } catch {
      setMessage("کد را به‌صورت دستی کپی کنید.");
    }
  }

  return (
    <div className="feature-stack">
      {(message || error) && (
        <div className={`inline-${error ? "error" : "success"}`} role="status">
          <span>{message || error}</span>
          <button type="button" aria-label="بستن پیام" onClick={clearNotice}>
            ×
          </button>
        </div>
      )}
      <section className="panel certificate-verify-panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>بررسی اعتبار گواهی</h2>
            <p>
              کد روی گواهی را وارد کنید تا اعتبار آن از پایگاه داده بررسی شود.
            </p>
          </div>
          <ShieldCheck size={21} />
        </div>
        <div className="certificate-verify-form">
          <label>
            کد اعتبارسنجی
            <input
              dir="ltr"
              value={code}
              onChange={(event) => setCode(event.target.value)}
              placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
            />
          </label>
          <button
            type="button"
            className="primary"
            onClick={() => void checkCode()}
            disabled={busy === "verify" || !code.trim()}
          >
            {busy === "verify" ? (
              "در حال بررسی…"
            ) : (
              <>
                <Search size={16} /> بررسی کد
              </>
            )}
          </button>
          {verified?.valid && (
            <span className="certificate-valid">
              <CheckCircle2 size={16} /> {verified.eventTitle} ·{" "}
              {verified.issuedAt ? date(verified.issuedAt) : ""}
            </span>
          )}
        </div>
      </section>
      <section className="panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>گواهی‌های حضور</h2>
            <p>
              {canIssue
                ? "پس از ثبت ورود، گواهی هر شرکت‌کننده را صادر کنید."
                : "گواهی‌های صادرشده برای بلیت‌های شما."}
            </p>
          </div>
          <div className="feature-actions">
            <select
              value={eventId}
              onChange={(event) => setEventId(event.target.value)}
            >
              <option value="all">همه رویدادها</option>
              {events.map((event) => (
                <option key={event.id} value={event.id}>
                  {event.title}
                </option>
              ))}
            </select>
            <label className="search-field">
              <Search size={16} />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="جستجوی رویداد یا کد"
              />
            </label>
          </div>
        </div>
        <div className="table-scroll">
          <table className="certificate-table">
            <thead>
              <tr>
                <th>رویداد</th>
                <th>نوع بلیت</th>
                <th>زمان ورود</th>
                <th>وضعیت گواهی</th>
                <th>کد اعتبارسنجی</th>
                <th>عملیات</th>
              </tr>
            </thead>
            <tbody>
              {attendedTickets.map((ticket) => {
                const event = events.find(
                  (item) => item.id === ticket.event_id,
                );
                const type = ticketTypes.find(
                  (item) => item.id === ticket.ticket_type_id,
                );
                const attendanceRow = attendance.find(
                  (item) => item.ticket_id === ticket.id,
                );
                const certificate = byTicket.get(ticket.id);
                return (
                  <tr key={ticket.id}>
                    <td>{event?.title ?? "—"}</td>
                    <td>{type?.name ?? "—"}</td>
                    <td>
                      {attendanceRow
                        ? date(attendanceRow.checked_in_at, {
                            day: "numeric",
                            month: "short",
                            hour: "2-digit",
                            minute: "2-digit",
                          })
                        : "—"}
                    </td>
                    <td>
                      <span
                        className={`status ${certificate ? "published" : "pending"}`}
                      >
                        {certificate ? "صادرشده" : "آماده صدور"}
                      </span>
                    </td>
                    <td>
                      {certificate ? (
                        <div className="certificate-code">
                          <code dir="ltr">
                            {certificate.verification_code.slice(0, 12)}…
                          </code>
                          <button
                            type="button"
                            aria-label="کپی کد"
                            onClick={() =>
                              void copy(certificate.verification_code)
                            }
                          >
                            <Copy size={14} />
                          </button>
                        </div>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {certificate ? (
                        <span className="certificate-issued">
                          <Check size={15} />{" "}
                          {date(certificate.issued_at, {
                            day: "numeric",
                            month: "short",
                          })}
                        </span>
                      ) : canIssue ? (
                        <button
                          type="button"
                          className="secondary compact"
                          onClick={() => void issue(ticket.id)}
                          disabled={busy === ticket.id}
                        >
                          {busy === ticket.id ? (
                            "در حال صدور…"
                          ) : (
                            <>
                              <FileCheck2 size={15} /> صدور گواهی
                            </>
                          )}
                        </button>
                      ) : (
                        "در انتظار صدور"
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!attendedTickets.length && (
            <div className="feature-empty">
              <Award size={30} />
              <p>
                برای این فیلتر، ورود تأییدشده‌ای برای صدور گواهی وجود ندارد.
              </p>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
