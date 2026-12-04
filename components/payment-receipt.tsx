"use client";
import * as Dialog from "@radix-ui/react-dialog";
import { date, number } from "@/lib/format";
import type { Payment } from "@/lib/types";
export function PaymentReceipt({ payment }: { payment: Payment }) {
  if (payment.status !== "verified") return null;
  return (
    <Dialog.Root>
      <Dialog.Trigger asChild>
        <button className="secondary compact">رسید پرداخت</button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content ticket-print" dir="rtl">
          <Dialog.Title>رسید پرداخت ای‌سالن</Dialog.Title>
          <Dialog.Description>
            پرداخت شما با موفقیت تأیید شده است.
          </Dialog.Description>
          <h2>{number(payment.amount / 10)} تومان</h2>
          <p>
            {date(payment.verified_at || payment.created_at, {
              year: "numeric",
              month: "long",
              day: "numeric",
              hour: "2-digit",
              minute: "2-digit",
            })}
          </p>
          <p>درگاه: {payment.provider === "zarinpal" ? "زرین‌پال" : "سامان"}</p>
          <p>شناسه تراکنش</p>
          <p className="ticket-code" dir="ltr">
            {payment.id}
          </p>
          <p>مرجع پرداخت: {payment.provider_reference}</p>
          <div className="feature-actions no-print">
            <button className="primary" onClick={() => window.print()}>
              چاپ / ذخیره PDF
            </button>
            <Dialog.Close className="secondary">بستن</Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
