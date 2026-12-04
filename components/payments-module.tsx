"use client";

import { useMemo, useState } from "react";
import {
  Check,
  CircleAlert,
  CreditCard,
  ExternalLink,
  LoaderCircle,
  ShieldCheck,
} from "lucide-react";
import { PaymentReceipt } from "./payment-receipt";
import { date, number } from "@/lib/format";
import { dataError } from "@/lib/errors";
import {
  recheckPayment,
  cancelTicketPayment,
  createBookingPayment,
  startGatewayCheckout,
} from "@/lib/repository";
import type { Booking, Payment, Role, Venue } from "@/lib/types";

type Props = {
  payments: Payment[];
  bookings: Booking[];
  venues: Venue[];
  role: Role;
  onRefresh: () => Promise<void>;
};

function needsReview(payment: Payment) {
  return (
    payment.status === "pending" &&
    Boolean(payment.checkout_started_at || payment.provider_reference)
  );
}
function paymentLabel(payment: Payment) {
  if (needsReview(payment)) return "در انتظار بررسی پرداخت";
  if (payment.metadata?.closure_reason === "expired") return "منقضی‌شده";
  if (payment.metadata?.closure_reason === "cancelled") return "لغوشده";
  return statusLabel(payment.status);
}
function statusLabel(status: string) {
  if (status === "verified") return "موفق";
  if (status === "failed") return "ناموفق";
  if (status === "refunded") return "برگشت‌خورده";
  return "در انتظار پرداخت";
}

function providerLabel(provider: string) {
  if (provider === "zarinpal") return "زرین‌پال";
  if (provider === "saman") return "سامان (SEP)";
  if (provider === "pending_gateway" || provider === "gateway")
    return "درگاه انتخاب‌نشده";
  return provider;
}

function submitRedirect(redirect: {
  method: "GET" | "POST";
  action: string;
  fields?: Record<string, string>;
}) {
  if (redirect.method === "GET") {
    window.location.assign(redirect.action);
    return;
  }
  const form = document.createElement("form");
  form.method = "POST";
  form.action = redirect.action;
  for (const [name, value] of Object.entries(redirect.fields ?? {})) {
    const input = document.createElement("input");
    input.type = "hidden";
    input.name = name;
    input.value = value;
    form.appendChild(input);
  }
  document.body.appendChild(form);
  form.submit();
}

export function PaymentsModule({
  payments,
  bookings,
  venues,
  role,
  onRefresh,
}: Props) {
  const [provider, setProvider] = useState<"zarinpal" | "saman">("zarinpal");
  const [busyBooking, setBusyBooking] = useState<string>();
  const [error, setError] = useState("");
  const canStartForAll =
    role === "venue_owner" ||
    role === "event_manager" ||
    role === "super_admin";
  const payableBookings = useMemo(
    () =>
      bookings.filter(
        (booking) =>
          booking.status !== "cancelled" &&
          Number(booking.total_amount ?? 0) > 0,
      ),
    [bookings],
  );
  const payableTicketPayments = useMemo(
    () =>
      payments.filter(
        (payment) =>
          !payment.booking_id &&
          payment.status === "pending" &&
          payment.amount > 0,
      ),
    [payments],
  );

  async function recheck(payment: Payment) {
    if (busyBooking) return;
    setBusyBooking(payment.id);
    setError("");
    try {
      const result = await recheckPayment(payment.id);
      if (result.status === "pending")
        setError(result.message ?? "نتیجه پرداخت هنوز مشخص نیست.");
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusyBooking(undefined);
    }
  }
  async function payBooking(booking: Booking) {
    if (busyBooking) return;
    setBusyBooking(booking.id);
    setError("");
    try {
      const intent = (await createBookingPayment(booking.id, provider)) as {
        paymentId: string;
        status: string;
      };
      const checkout = (await startGatewayCheckout(
        intent.paymentId,
        provider,
      )) as {
        redirect: {
          method: "GET" | "POST";
          action: string;
          fields?: Record<string, string>;
        };
      };
      submitRedirect(checkout.redirect);
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusyBooking(undefined);
      await onRefresh().catch((e) => setError(dataError(e)));
    }
  }

  async function cancelOrder(payment: Payment) {
    if (busyBooking) return;
    if (!window.confirm("سفارش بلیت لغو و ظرفیت آزاد شود؟")) return;
    setBusyBooking(payment.id);
    setError("");
    try {
      await cancelTicketPayment(payment.id);
      await onRefresh();
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusyBooking(undefined);
    }
  }

  async function payExisting(payment: Payment) {
    if (busyBooking) return;
    setBusyBooking(payment.id);
    setError("");
    try {
      const checkout = (await startGatewayCheckout(payment.id, provider)) as {
        redirect: {
          method: "GET" | "POST";
          action: string;
          fields?: Record<string, string>;
        };
      };
      submitRedirect(checkout.redirect);
    } catch (e) {
      setError(dataError(e));
    } finally {
      setBusyBooking(undefined);
      await onRefresh().catch((e) => setError(dataError(e)));
    }
  }

  return (
    <div className="feature-stack payment-stack">
      {payments.some(needsReview) && (
        <div className="inline-error" role="status">
          <span>
            برخی پرداخت‌ها شروع شده‌اند و نتیجه نهایی آن‌ها هنوز مشخص نیست. پس
            از بازگشت از درگاه، وضعیت را تازه‌سازی کنید. اگر تغییری نکرد، شناسه
            تراکنش را برای پشتیبانی ارسال کنید.
          </span>
          <button
            type="button"
            onClick={() =>
              void onRefresh().catch((e) => setError(dataError(e)))
            }
          >
            تازه‌سازی وضعیت
          </button>
        </div>
      )}
      {error && (
        <div className="inline-error" role="alert">
          <CircleAlert size={17} />
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setError("")}
            aria-label="بستن خطا"
          >
            ×
          </button>
        </div>
      )}
      <section className="panel payment-intro-panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>تراکنش‌ها و پرداخت امن</h2>
            <p>
              پس از تأیید بانک، وضعیت سفارش و رسید پرداخت به‌روزرسانی می‌شود.
            </p>
          </div>
          <span className="soft-count">
            <ShieldCheck size={14} /> تأیید بانکی پرداخت
          </span>
        </div>
        <div className="payment-provider-row">
          <div>
            <b>درگاه پرداخت</b>
            <small>درگاه موردنظر را برای پرداخت سفارش انتخاب کنید.</small>
          </div>
          <select
            value={provider}
            onChange={(e) =>
              setProvider(e.target.value as "zarinpal" | "saman")
            }
          >
            <option value="zarinpal">زرین‌پال</option>
            <option value="saman">سامان (SEP)</option>
          </select>
        </div>
      </section>
      {payableBookings.length > 0 && (
        <section className="panel payment-checkout-panel">
          <div className="panel-heading feature-heading">
            <div>
              <h2>پرداخت رزروهای سالن</h2>
              <p>
                برای رزروهای دارای مبلغ، پرداخت را از طریق درگاه انتخاب‌شده شروع
                کنید.
              </p>
            </div>
            <CreditCard size={20} />
          </div>
          <div className="payment-booking-list">
            {payableBookings.map((booking) => {
              const existing = payments.find(
                (payment) =>
                  payment.booking_id === booking.id &&
                  ["pending", "verified"].includes(payment.status),
              );
              const venue = venues.find((item) => item.id === booking.venue_id);
              const allowed = canStartForAll || role === "customer";
              return (
                <article className="payment-booking-row" key={booking.id}>
                  <div>
                    <b>{venue?.name ?? "سالن"}</b>
                    <small>
                      {date(booking.starts_at, {
                        day: "numeric",
                        month: "long",
                      })}{" "}
                      · {number(booking.total_amount ?? 0)} تومان
                    </small>
                  </div>
                  <span
                    className={`status ${existing?.status === "verified" ? "published" : "pending"}`}
                  >
                    {existing ? paymentLabel(existing) : "بدون تراکنش"}
                  </span>
                  {allowed &&
                    existing?.status !== "verified" &&
                    (!existing || !needsReview(existing)) && (
                      <button
                        type="button"
                        className="primary compact"
                        onClick={() => void payBooking(booking)}
                        disabled={busyBooking === booking.id}
                      >
                        {busyBooking === booking.id ? (
                          <LoaderCircle size={15} className="animate-spin" />
                        ) : (
                          <ExternalLink size={15} />
                        )}{" "}
                        پرداخت با {providerLabel(provider)}
                      </button>
                    )}
                  {existing?.status === "verified" && (
                    <span className="payment-done">
                      <Check size={15} /> پرداخت تأییدشده
                    </span>
                  )}
                </article>
              );
            })}
          </div>
        </section>
      )}
      {payableTicketPayments.length > 0 && (
        <section className="panel payment-checkout-panel">
          <div className="panel-heading feature-heading">
            <div>
              <h2>بلیت‌های در انتظار پرداخت</h2>
              <p>پرداخت بلیت‌های پولی از همان درگاه امن انجام می‌شود.</p>
            </div>
            <CreditCard size={20} />
          </div>
          <div className="payment-booking-list">
            {payableTicketPayments.map((payment) => (
              <article className="payment-booking-row" key={payment.id}>
                <div>
                  <b>سفارش بلیت</b>
                  <small>
                    {date(payment.created_at, {
                      day: "numeric",
                      month: "long",
                    })}{" "}
                    · {number(payment.amount / 10)} تومان
                  </small>
                </div>
                <span className="status pending">{paymentLabel(payment)}</span>
                <button
                  type="button"
                  className="primary compact"
                  onClick={() => void payExisting(payment)}
                  disabled={busyBooking === payment.id || needsReview(payment)}
                >
                  {busyBooking === payment.id ? (
                    <LoaderCircle size={15} className="animate-spin" />
                  ) : (
                    <ExternalLink size={15} />
                  )}{" "}
                  پرداخت با {providerLabel(provider)}
                </button>
              </article>
            ))}
          </div>
        </section>
      )}
      <section className="panel payment-history-panel">
        <div className="panel-heading feature-heading">
          <div>
            <h2>تاریخچه تراکنش‌ها</h2>
            <p>رسید و وضعیت تأیید پرداخت‌های این سازمان.</p>
          </div>
          <span className="soft-count">{number(payments.length)} تراکنش</span>
        </div>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>تاریخ</th>
                <th>مرجع</th>
                <th>درگاه</th>
                <th>مبلغ</th>
                <th>وضعیت</th>
                <th>تأیید</th>
              </tr>
            </thead>
            <tbody>
              {payments.map((payment) => (
                <tr key={payment.id}>
                  <td>
                    {!payment.booking_id &&
                      payment.status === "pending" &&
                      !payment.provider_reference &&
                      !payment.checkout_started_at && (
                        <button
                          type="button"
                          className="secondary compact"
                          disabled={busyBooking === payment.id}
                          onClick={() => void cancelOrder(payment)}
                        >
                          لغو سفارش بلیت
                        </button>
                      )}
                    {date(payment.created_at, {
                      day: "numeric",
                      month: "short",
                      year: "numeric",
                    })}
                  </td>
                  <td>
                    {needsReview(payment) && (
                      <button
                        type="button"
                        className="secondary compact"
                        disabled={busyBooking === payment.id}
                        onClick={() => void recheck(payment)}
                      >
                        استعلام درگاه
                      </button>
                    )}
                    <code>
                      {payment.provider_reference ?? payment.id.slice(0, 8)}
                    </code>
                  </td>
                  <td>{providerLabel(payment.provider)}</td>
                  <td>{number(payment.amount / 10)} تومان</td>
                  <td>
                    <span
                      className={`status ${payment.status === "verified" ? "published" : payment.status === "failed" ? "draft" : "pending"}`}
                    >
                      {paymentLabel(payment)}
                    </span>
                  </td>
                  <td>
                    <PaymentReceipt payment={payment} />
                    {payment.verified_at
                      ? date(payment.verified_at, {
                          hour: "2-digit",
                          minute: "2-digit",
                        })
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!payments.length && (
          <div className="feature-empty">
            <CreditCard size={30} />
            <p>هنوز تراکنشی برای نمایش وجود ندارد.</p>
          </div>
        )}
      </section>
    </div>
  );
}
