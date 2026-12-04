"use client";
import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Printer, QrCode, X } from "lucide-react";
import QRCode from "qrcode";
import { date } from "@/lib/format";
import type { Event, Ticket, TicketType } from "@/lib/types";

export function TicketDocument({
  ticket,
  event,
  type,
}: {
  ticket: Ticket;
  event?: Event;
  type?: TicketType;
}) {
  const [open, setOpen] = useState(false);
  const [qr, setQr] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    if (open)
      QRCode.toDataURL(ticket.qr_token, {
        width: 288,
        margin: 4,
        errorCorrectionLevel: "M",
      })
        .then((value) => {
          if (active) {
            setQr(value);
            setError("");
          }
        })
        .catch(() => {
          if (active) setError("ساخت QR انجام نشد؛ از کد ورود استفاده کنید.");
        });
    return () => {
      active = false;
    };
  }, [open, ticket.qr_token]);
  if (ticket.status !== "issued") return null;
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <button className="secondary compact">
          <QrCode size={16} /> نمایش و چاپ بلیت
        </button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content ticket-print" dir="rtl">
          <Dialog.Title>بلیت ورود · ای‌سالن</Dialog.Title>
          <Dialog.Description>
            این بلیت را هنگام ورود همراه داشته باشید. کد ورود را با دیگران به
            اشتراک نگذارید.
          </Dialog.Description>
          <h2>{event?.title ?? "بلیت رویداد"}</h2>
          <p>{type?.name}</p>
          <p>
            {event
              ? date(event.starts_at, {
                  year: "numeric",
                  month: "long",
                  day: "numeric",
                  hour: "2-digit",
                  minute: "2-digit",
                })
              : ""}
          </p>
          {qr ? (
            <img src={qr} width={288} height={288} alt="QR ورود به رویداد" />
          ) : (
            <p role="status">{error || "در حال ساخت QR…"}</p>
          )}
          <p className="ticket-code" dir="ltr">
            {ticket.qr_token}
          </p>
          <p>
            شناسه بلیت: <span dir="ltr">{ticket.id}</span>
          </p>
          <div className="feature-actions no-print">
            <button
              className="primary"
              disabled={!qr}
              onClick={() => window.print()}
            >
              <Printer size={16} /> چاپ / ذخیره PDF
            </button>
            <Dialog.Close className="secondary">
              <X size={16} /> بستن
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
