"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  Camera,
  CheckCircle2,
  Clock3,
  QrCode,
  ScanLine,
  Search,
  ShieldCheck,
  StopCircle,
} from "lucide-react";
import jsQR from "jsqr";
import { date, number } from "@/lib/format";
import { dataError } from "@/lib/errors";
import { checkInTicket } from "@/lib/repository";
import type {
  Attendance,
  Event,
  Role,
  Ticket as TicketRow,
  TicketType,
} from "@/lib/types";

type Barcode = { rawValue?: string };
type Detector = { detect: (source: HTMLVideoElement) => Promise<Barcode[]> };
type DetectorConstructor = new (options?: { formats?: string[] }) => Detector;
declare global {
  interface Window {
    BarcodeDetector?: DetectorConstructor;
  }
}

type Props = {
  events: Event[];
  ticketTypes: TicketType[];
  tickets: TicketRow[];
  attendance: Attendance[];
  role: Role;
  onRefresh: () => Promise<void>;
};

export function AttendanceModule({
  events,
  ticketTypes,
  tickets,
  attendance,
  role,
  onRefresh,
}: Props) {
  const canOperate =
    role === "venue_owner" ||
    role === "event_manager" ||
    role === "checkin_operator" ||
    role === "super_admin";
  const [eventId, setEventId] = useState("all");
  const [token, setToken] = useState("");
  const [query, setQuery] = useState("");
  const [ticketQuery, setTicketQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const videoRef = useRef<HTMLVideoElement>(null);
  const cameraGeneration = useRef(0);
  const scanBusy = useRef(false);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<number | undefined>(undefined);
  const visibleTickets = useMemo(
    () =>
      tickets.filter(
        (ticket) => eventId === "all" || ticket.event_id === eventId,
      ),
    [tickets, eventId],
  );
  const visibleAttendance = useMemo(
    () =>
      attendance
        .filter((row) =>
          visibleTickets.some((ticket) => ticket.id === row.ticket_id),
        )
        .filter((row) => {
          const ticket = tickets.find((item) => item.id === row.ticket_id);
          const event = events.find((item) => item.id === ticket?.event_id);
          return (
            !query ||
            `${event?.title ?? ""} ${ticket?.qr_token ?? ""}`
              .toLocaleLowerCase()
              .includes(query.toLocaleLowerCase())
          );
        }),
    [attendance, visibleTickets, tickets, events, query],
  );
  const lookup = ticketQuery.trim().toLowerCase();
  const ticketMatches = lookup.length >= 4
    ? visibleTickets.filter((ticket) =>
        ticket.status === "issued" &&
        (ticket.id.toLowerCase().startsWith(lookup) ||
          ticket.qr_token.toLowerCase().startsWith(lookup)),
      ).slice(0, 8)
    : [];

  useEffect(() => () => stopCamera(), []);

  async function submit(value = token) {
    if (!canOperate || !value.trim() || scanBusy.current) return;
    scanBusy.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const recordId = await checkInTicket(value.trim());
      setNotice(
        attendance.some((row) => row.id === recordId)
          ? "این بلیت قبلاً پذیرش شده است؛ ورود جدیدی ثبت نشد."
          : "ورود با موفقیت ثبت شد.",
      );
      setToken("");
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      scanBusy.current = false;
      setBusy(false);
    }
  }

  async function startCamera() {
    setError("");
    if (!navigator.mediaDevices?.getUserMedia) {
      setError("مرورگر شما به دوربین دسترسی نمی‌دهد؛ کد را دستی وارد کنید.");
      return;
    }
    const version = ++cameraGeneration.current;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
        audio: false,
      });
      if (version !== cameraGeneration.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      if (version !== cameraGeneration.current) return;
      setScanning(true);
      let detector: Detector | null = null;
      try {
        if (window.BarcodeDetector)
          detector = new window.BarcodeDetector({ formats: ["qr_code"] });
      } catch {
        /* Some browsers expose the API without QR support; use jsQR. */
      }
      const canvas = document.createElement("canvas");
      const context = canvas.getContext("2d", { willReadFrequently: true });
      const scan = async () => {
        if (
          version !== cameraGeneration.current ||
          !videoRef.current ||
          !streamRef.current
        )
          return;
        try {
          let value: string | undefined;
          if (detector) {
            try {
              const results = await detector.detect(videoRef.current);
              value = results.find((item) => item.rawValue)?.rawValue;
            } catch {
              detector = null;
            }
          }
          if (
            !detector &&
            context &&
            videoRef.current.readyState >= 2 &&
            videoRef.current.videoWidth > 0
          ) {
            canvas.width = 640;
            canvas.height = Math.round(
              (640 * videoRef.current.videoHeight) /
                videoRef.current.videoWidth,
            );
            context.drawImage(
              videoRef.current,
              0,
              0,
              canvas.width,
              canvas.height,
            );
            const frame = context.getImageData(
              0,
              0,
              canvas.width,
              canvas.height,
            );
            value = jsQR(frame.data, frame.width, frame.height)?.data;
          }
          if (version !== cameraGeneration.current) return;
          if (value) {
            stopCamera();
            await submit(value);
            return;
          }
        } catch {
          /* keep camera alive */
        }
        if (version === cameraGeneration.current)
          timerRef.current = window.setTimeout(() => void scan(), 250);
      };
      void scan();
    } catch {
      setError(
        "دوربین باز نشد. اجازه دسترسی دوربین را بررسی کنید یا کد بلیت را دستی وارد کنید.",
      );
      stopCamera();
    }
  }

  function stopCamera() {
    ++cameraGeneration.current;
    if (timerRef.current) window.clearTimeout(timerRef.current);
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setScanning(false);
  }

  return (
    <div className="feature-stack">
      {(error || notice) && (
        <div className={`inline-${error ? "error" : "success"}`} role="status">
          <span>{error || notice}</span>
          <button
            type="button"
            onClick={() => {
              setError("");
              setNotice("");
            }}
            aria-label="بستن پیام"
          >
            ×
          </button>
        </div>
      )}
      {!canOperate && (
        <div className="inline-error">
          <ShieldCheck size={17} />
          <span>برای ثبت ورود، نقش اپراتور حضور یا مدیر رویداد لازم است.</span>
        </div>
      )}
      <section className="panel checkin-panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>ثبت ورود با QR</h2>
            <p>کد بلیت را اسکن کنید؛ هر بلیت فقط یک‌بار معتبر است.</p>
          </div>
          <ScanLine size={22} />
        </div>
        <div className="scanner-layout">
          <div className="scanner-box">
            <video
              ref={videoRef}
              muted
              playsInline
              style={{ display: scanning ? "block" : "none" }}
            />
            {scanning ? (
              <>
                <div className="scanner-frame" />
                <button
                  type="button"
                  className="secondary scanner-stop"
                  onClick={stopCamera}
                >
                  <StopCircle size={16} /> توقف دوربین
                </button>
              </>
            ) : (
              <>
                <QrCode size={50} />
                <strong>اسکنر آماده است</strong>
                <p>
                  برای مرورگرهای سازگار، دوربین را باز کنید یا کد را دستی وارد
                  کنید.
                </p>
                <button
                  type="button"
                  className="primary"
                  onClick={() => void startCamera()}
                  disabled={!canOperate || busy}
                >
                  <Camera size={17} /> بازکردن دوربین
                </button>
              </>
            )}
          </div>
          <div className="manual-checkin">
            <label>
              کد QR بلیت
              <input
                dir="ltr"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                disabled={!canOperate || busy}
              />
            </label>
            <button
              type="button"
              className="primary"
              onClick={() => void submit()}
              disabled={!canOperate || busy || !token.trim()}
            >
              <CheckCircle2 size={17} /> {busy ? "در حال بررسی…" : "ثبت ورود"}
            </button>
            <small>
              کد در بلیت مشتری نمایش داده می‌شود و اطلاعات شخصی را افشا نمی‌کند.
            </small>
            {canOperate && (
              <details className="feature-hint">
                <summary>جست‌وجوی بلیت بدون اسکن</summary>
                <label>
                  ابتدای شناسه یا کد بلیت
                  <input
                    dir="ltr"
                    value={ticketQuery}
                    onChange={(e) => setTicketQuery(e.target.value)}
                    maxLength={36}
                    placeholder="حداقل ۴ کاراکتر"
                  />
                </label>
                {lookup.length >= 4 && ticketMatches.length === 0 && (
                  <p role="status">بلیت صادرشده‌ای در رویدادهای انتخابی پیدا نشد.</p>
                )}
                {ticketMatches.length > 0 && (
                  <ul>
                    {ticketMatches.map((ticket) => {
                      const checked = attendance.some((row) => row.ticket_id === ticket.id);
                      return (
                        <li key={ticket.id}>
                          {events.find((event) => event.id === ticket.event_id)?.title ?? "رویداد"}{" "}
                          <code dir="ltr">{ticket.id.slice(0, 8)}</code>{" "}
                          <button
                            type="button"
                            className="secondary compact"
                            disabled={busy || checked}
                            onClick={() => void submit(ticket.qr_token)}
                          >
                            {checked ? "پذیرش شده" : "ثبت ورود"}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </details>
            )}
          </div>
        </div>
      </section>
      <section className="panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>گزارش حضور</h2>
            <p>
              {number(visibleAttendance.length)} ورود ثبت‌شده از{" "}
              {number(
                visibleTickets.filter((ticket) => ticket.status === "issued")
                  .length,
              )}{" "}
              بلیت صادرشده
            </p>
          </div>
          <div className="feature-actions">
            <select
              value={eventId}
              onChange={(e) => setEventId(e.target.value)}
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
                onChange={(e) => setQuery(e.target.value)}
                placeholder="جستجو"
              />
            </label>
          </div>
        </div>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>رویداد</th>
                <th>نوع بلیت</th>
                <th>کد بلیت</th>
                <th>زمان ورود</th>
                <th>اپراتور</th>
              </tr>
            </thead>
            <tbody>
              {visibleAttendance.map((row) => {
                const ticket = tickets.find(
                  (item) => item.id === row.ticket_id,
                );
                const event = events.find(
                  (item) => item.id === ticket?.event_id,
                );
                const type = ticketTypes.find(
                  (item) => item.id === ticket?.ticket_type_id,
                );
                return (
                  <tr key={row.id}>
                    <td>{event?.title ?? "—"}</td>
                    <td>{type?.name ?? "—"}</td>
                    <td>
                      <code dir="ltr">{ticket?.qr_token.slice(0, 12)}…</code>
                    </td>
                    <td>
                      <span className="attendance-time">
                        <Clock3 size={14} />
                        {date(row.checked_in_at, {
                          hour: "2-digit",
                          minute: "2-digit",
                        })}{" "}
                        · {date(row.checked_in_at)}
                      </span>
                    </td>
                    <td>{row.operator_id.slice(0, 8)}…</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!visibleAttendance.length && (
            <div className="feature-empty">
              <Clock3 size={30} />
              <p>هنوز ورود ثبت نشده است.</p>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
