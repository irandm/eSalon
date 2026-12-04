"use client";
import { useMemo, useState } from "react";
import { Download } from "lucide-react";
import { date, dateKey, number } from "@/lib/format";
import { downloadCsv } from "@/lib/csv";
import type { WorkspaceData } from "@/lib/types";

export function ReportsModule({ data }: { data: WorkspaceData }) {
  const [from, setFrom] = useState(""),
    [to, setTo] = useState("");
  const [kind, setKind] = useState<"payments" | "bookings" | "attendance">(
    "payments",
  );
  const invalid = Boolean(from && to && from > to);
  const rows = useMemo(() => {
    const inRange = (value: string) => {
      const day = dateKey(value);
      return !invalid && (!from || day >= from) && (!to || day <= to);
    };
    if (kind === "payments")
      return data.payments
        .filter((p) => inRange(p.verified_at || p.created_at))
        .map((p) => [
          p.id,
          date(p.verified_at || p.created_at, {
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
          }),
          p.provider,
          p.amount / 10,
          p.status,
          p.provider_reference ?? "",
        ]);
    if (kind === "bookings")
      return data.bookings
        .filter((b) => inRange(b.starts_at))
        .map((b) => [
          b.id,
          date(b.starts_at, {
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
          }),
          data.venues.find((v) => v.id === b.venue_id)?.name ?? "سالن",
          b.total_amount ?? 0,
          b.status,
          b.customer_note ?? "",
        ]);
    return data.attendance
      .filter((a) => inRange(a.checked_in_at))
      .map((a) => {
        const t = data.tickets.find((t) => t.id === a.ticket_id);
        return [
          a.id,
          date(a.checked_in_at, {
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
          }),
          data.events.find((e) => e.id === t?.event_id)?.title ?? "رویداد",
          t?.id ?? "",
          a.operator_id,
          "ثبت‌شده",
        ];
      });
  }, [data, from, to, kind, invalid]);
  const headers =
    kind === "payments"
      ? ["شناسه", "تاریخ", "درگاه", "مبلغ (تومان)", "وضعیت", "مرجع"]
      : kind === "bookings"
        ? ["شناسه", "شروع رزرو", "سالن", "مبلغ (تومان)", "وضعیت", "توضیحات"]
        : ["شناسه", "زمان ورود", "رویداد", "بلیت", "اپراتور", "وضعیت"];
  const verifiedTotal =
    kind === "payments"
      ? rows
          .filter((row) => row[4] === "verified")
          .reduce((n, row) => n + Number(row[3]), 0)
      : null;
  return (
    <section className="panel">
      <div className="panel-heading feature-heading">
        <div>
          <h2>گزارش عملکرد</h2>
          <p>
            تاریخ نمایش شمسی؛ ورودی بازه میلادی و محاسبه روز بر اساس تهران است.
          </p>
        </div>
        <button
          className="primary"
          disabled={invalid || !rows.length}
          onClick={() => downloadCsv(`e-salon-${kind}.csv`, [headers, ...rows])}
        >
          <Download size={16} /> دریافت CSV
        </button>
      </div>
      <div className="report-filters">
        <label>
          گزارش
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as typeof kind)}
          >
            <option value="payments">تراکنش‌ها</option>
            <option value="bookings">رزرو سالن</option>
            <option value="attendance">حضور</option>
          </select>
        </label>
        <label>
          از تاریخ
          <input
            type="date"
            value={from}
            onChange={(e) => setFrom(e.target.value)}
          />
        </label>
        <label>
          تا تاریخ
          <input
            type="date"
            value={to}
            onChange={(e) => setTo(e.target.value)}
          />
        </label>
        <span>
          {number(rows.length)} رکورد
          {verifiedTotal !== null &&
            ` · درآمد تأییدشده: ${number(verifiedTotal)} تومان`}
        </span>
      </div>
      {invalid && (
        <p className="inline-error">تاریخ پایان نباید قبل از شروع باشد.</p>
      )}
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              {headers.map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row[0]}>
                {row.map((v, i) => (
                  <td key={i}>{typeof v === "number" ? number(v) : v}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && (
          <p className="feature-empty">رکوردی در این بازه وجود ندارد.</p>
        )}
      </div>
    </section>
  );
}
