"use client";
import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { useState } from "react";
import { venueSchema } from "@/lib/validation";
import type { Venue } from "@/lib/types";
export function VenueDialog({
  open,
  onOpenChange,
  venue,
  onSave,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  venue?: Venue;
  onSave: (data: Omit<Venue, "id" | "organization_id">) => Promise<void>;
}) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    const f = new FormData(e.currentTarget);
    const parsed = venueSchema.safeParse({
      name: f.get("name"),
      address: f.get("address"),
      capacity: f.get("capacity"),
      price: f.get("price"),
      facilities: String(f.get("facilities"))
        .split(/[,،]/)
        .map((s) => s.trim())
        .filter(Boolean),
      images: String(f.get("images"))
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean),
      active: f.get("active") === "on",
    });
    if (!parsed.success) {
      setError(parsed.error.issues[0].message);
      return;
    }
    setBusy(true);
    try {
      await onSave(parsed.data);
      onOpenChange(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "ذخیره انجام نشد");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(v) => {
        if (!busy) {
          setError("");
          onOpenChange(v);
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content" dir="rtl">
          <Dialog.Title>
            {venue ? "ویرایش سالن" : "افزودن سالن جدید"}
          </Dialog.Title>
          <Dialog.Description>
            اطلاعات سالن و امکانات آن را وارد کنید.
          </Dialog.Description>
          <Dialog.Close
            className="dialog-close"
            aria-label="بستن"
            disabled={busy}
          >
            <X size={20} />
          </Dialog.Close>
          <form onSubmit={submit} key={venue?.id ?? "new"}>
            <label>
              نام سالن
              <input
                name="name"
                defaultValue={venue?.name}
                required
                maxLength={120}
                placeholder="مثلاً سالن همایش آفتاب"
              />
            </label>
            <label>
              آدرس
              <input
                name="address"
                defaultValue={venue?.address}
                required
                placeholder="شهر، خیابان، پلاک"
              />
            </label>
            <div className="form-row">
              <label>
                ظرفیت (نفر)
                <input
                  type="number"
                  name="capacity"
                  min={1}
                  max={100000}
                  defaultValue={venue?.capacity ?? 100}
                  required
                />
              </label>
              <label>
                قیمت رزرو (تومان)
                <input
                  type="number"
                  name="price"
                  min={0}
                  max={1000000000000}
                  defaultValue={venue?.price ?? 0}
                  required
                />
              </label>
            </div>
            <label>
              امکانات (با ویرگول جدا کنید)
              <input
                name="facilities"
                defaultValue={venue?.facilities.join("، ")}
                placeholder="پارکینگ، سیستم صوتی، اینترنت"
              />
            </label>
            <label>
              آدرس تصاویر (هر لینک HTTPS در یک خط)
              <textarea
                name="images"
                dir="ltr"
                rows={2}
                defaultValue={venue?.images.join("\n")}
                placeholder="https://…"
              />
            </label>
            <label className="checkbox-label">
              <input
                name="active"
                type="checkbox"
                defaultChecked={venue?.active ?? true}
              />
              سالن فعال است
            </label>
            {error && (
              <p role="alert" className="error">
                {error}
              </p>
            )}
            <div className="dialog-actions">
              <button className="primary" disabled={busy}>
                {busy ? "در حال ذخیره…" : "ذخیره سالن"}
              </button>
              <Dialog.Close className="secondary" type="button" disabled={busy}>
                انصراف
              </Dialog.Close>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
