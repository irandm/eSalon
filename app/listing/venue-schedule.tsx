"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { CalendarDays, Package } from "lucide-react";
import { z } from "zod";
import { date, dateKey, number } from "@/lib/format";
import { supabase } from "@/lib/supabase";
import styles from "./listing.module.css";

const timestamp = z
  .string()
  .refine((value) => Number.isFinite(Date.parse(value)));
const money = z.number().int().nonnegative().safe();
const scheduleSchema = z.object({
  blocked: z.array(z.object({ starts_at: timestamp, ends_at: timestamp })),
  equipment: z.array(
    z.object({
      id: z.string().uuid(),
      name: z.string(),
      quantity: z.number().int().nonnegative(),
      unit_price: money,
    }),
  ),
  base_price: money,
});
type Schedule = z.infer<typeof scheduleSchema>;
type Period = { start: number; end: number };
type State =
  | { status: "loading" | "error" | "missing" }
  | { status: "ready"; data: Schedule };

function validDay(day: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return false;
  const value = new Date(`${day}T12:00:00Z`);
  return (
    Number.isFinite(value.getTime()) && value.toISOString().slice(0, 10) === day
  );
}

function midnight(day: string) {
  const utc = new Date(`${day}T00:00:00Z`);
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Tehran",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(utc);
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    Number(parts.find((item) => item.type === type)?.value);
  const localAsUtc = Date.UTC(
    part("year"),
    part("month") - 1,
    part("day"),
    part("hour"),
    part("minute"),
    part("second"),
  );
  return utc.getTime() - (localAsUtc - utc.getTime());
}

function dailyPeriods(day: string, intervals: Schedule["blocked"]) {
  const start = midnight(day);
  const nextDay = new Date(`${day}T12:00:00Z`);
  nextDay.setUTCDate(nextDay.getUTCDate() + 1);
  const end = midnight(nextDay.toISOString().slice(0, 10));
  const blocked: Period[] = [];
  intervals
    .map((period) => ({
      start: Math.max(start, Date.parse(period.starts_at)),
      end: Math.min(end, Date.parse(period.ends_at)),
    }))
    .filter((period) => period.end > period.start)
    .sort((left, right) => left.start - right.start)
    .forEach((period) => {
      const previous = blocked.at(-1);
      if (previous && period.start <= previous.end)
        previous.end = Math.max(previous.end, period.end);
      else blocked.push({ ...period });
    });
  const free: Period[] = [];
  let cursor = start;
  for (const period of blocked) {
    if (period.start > cursor) free.push({ start: cursor, end: period.start });
    cursor = period.end;
  }
  if (cursor < end) free.push({ start: cursor, end });
  return { blocked, free, end };
}

function periodLabel(period: Period, endOfDay: number) {
  const clock = (value: number) =>
    date(new Date(value).toISOString(), {
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    });
  return `${clock(period.start)} تا ${period.end === endOfDay ? "۲۴:۰۰" : clock(period.end)}`;
}

function ScheduleDay({ venueId, day }: { venueId: string; day: string }) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [quantities, setQuantities] = useState<Record<string, number>>({});
  useEffect(() => {
    const controller = new AbortController();
    const client = supabase;
    setState({ status: "loading" });
    async function load() {
      try {
        if (!client) throw new Error("Not configured");
        const { data, error } = await client
          .rpc("public_venue_schedule", { p_venue_id: venueId, p_day: day })
          .abortSignal(controller.signal);
        if (controller.signal.aborted) return;
        if (error) throw error;
        setState(
          data === null
            ? { status: "missing" }
            : { status: "ready", data: scheduleSchema.parse(data) },
        );
      } catch {
        if (!controller.signal.aborted) setState({ status: "error" });
      }
    }
    void load();
    return () => controller.abort();
  }, [venueId, day, attempt]);
  const schedule = state.status === "ready" ? state.data : null;
  const periods = useMemo(
    () => (schedule ? dailyPeriods(day, schedule.blocked) : null),
    [schedule, day],
  );
  if (state.status === "loading")
    return (
      <p role="status" className={styles.scheduleHint}>
        در حال دریافت تقویم و تجهیزات…
      </p>
    );
  if (state.status === "missing")
    return (
      <p role="alert" className={styles.scheduleHint}>
        این سالن دیگر برای رزرو در دسترس نیست.
      </p>
    );
  if (state.status === "error" || !schedule || !periods)
    return (
      <div className={styles.scheduleError}>
        <p role="alert">
          دریافت تقویم و قیمت تجهیزات ممکن نشد؛ اطلاعات زمان‌های آزاد هنوز مشخص
          نیست.
        </p>
        <button
          type="button"
          className={styles.secondary}
          onClick={() => setAttempt((value) => value + 1)}
        >
          تلاش دوباره برای تقویم
        </button>
      </div>
    );
  const equipmentTotal = schedule.equipment.reduce(
    (total, item) =>
      total +
      item.unit_price * Math.min(item.quantity, quantities[item.id] ?? 0),
    0,
  );
  const total = schedule.base_price + equipmentTotal;
  const validTotal = Number.isSafeInteger(total);

  return (
    <>
      <div className={styles.scheduleColumns}>
        <div className={styles.timePanel}>
          <h3>بازه‌های بدون تداخل ثبت‌شده</h3>
          {periods.free.length ? (
            <ul className={styles.freePeriods}>
              {periods.free.map((period) => (
                <li key={period.start}>
                  <span dir="rtl">{periodLabel(period, periods.end)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p>تمام این روز مسدود یا رزروشده است.</p>
          )}
        </div>
        <div className={styles.timePanel}>
          <h3>بازه‌های رزرو یا مسدودشده</h3>
          {periods.blocked.length ? (
            <ul className={styles.blockedPeriods}>
              {periods.blocked.map((period) => (
                <li key={period.start}>
                  <span dir="rtl">{periodLabel(period, periods.end)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p>برای این روز تداخل ثبت‌شده‌ای وجود ندارد.</p>
          )}
        </div>
      </div>
      <p className={styles.scheduleHint}>
        همهٔ ساعت‌ها به وقت تهران است. این تقویم تداخل‌های ثبت‌شده را نشان
        می‌دهد؛ زمان گذشته قابل رزرو نیست و ظرفیت در لحظهٔ ثبت سفارش دوباره
        بررسی می‌شود.
      </p>
      <div className={styles.estimate}>
        <div>
          <h3>
            <Package size={19} aria-hidden="true" /> برآورد اجاره با تجهیزات
          </h3>
          <p className={styles.scheduleHint}>
            قیمت پایه برای یک بازهٔ رزرو است و در تعداد ساعت ضرب نمی‌شود. تعداد
            تجهیزات، سقف موجودی سالن است؛ امکان رزرو آن‌ها برای زمان دلخواه در
            پنل مشتری بررسی می‌شود.
          </p>
          {schedule.equipment.length ? (
            <ul className={styles.equipmentList}>
              {schedule.equipment.map((item) => (
                <li key={item.id}>
                  <div>
                    <strong>{item.name}</strong>
                    <p>
                      {number(item.unit_price)} تومان برای هر واحد · موجودی{" "}
                      {number(item.quantity)}
                    </p>
                  </div>
                  <label>
                    تعداد
                    <input
                      type="number"
                      inputMode="numeric"
                      min={0}
                      max={item.quantity}
                      step={1}
                      value={quantities[item.id] ?? 0}
                      disabled={item.quantity === 0}
                      aria-label={`تعداد ${item.name}`}
                      onChange={(event) => {
                        const value = Number(event.target.value);
                        setQuantities((current) => ({
                          ...current,
                          [item.id]: Number.isFinite(value)
                            ? Math.min(
                                item.quantity,
                                Math.max(0, Math.floor(value)),
                              )
                            : 0,
                        }));
                      }}
                    />
                  </label>
                </li>
              ))}
            </ul>
          ) : (
            <p className={styles.scheduleHint}>
              تجهیزات قابل انتخابی برای این سالن ثبت نشده است.
            </p>
          )}
        </div>
        <aside className={styles.quote} aria-label="برآورد هزینه">
          <dl>
            <div>
              <dt>اجارهٔ سالن</dt>
              <dd>{number(schedule.base_price)} تومان</dd>
            </div>
            <div>
              <dt>تجهیزات انتخاب‌شده</dt>
              <dd>{number(equipmentTotal)} تومان</dd>
            </div>
            <div className={styles.quoteTotal}>
              <dt>جمع برآورد</dt>
              <dd aria-live="polite">
                {validTotal
                  ? `${number(total)} تومان`
                  : "مبلغ خارج از محدوده است"}
              </dd>
            </div>
          </dl>
          <p>
            این برآورد، رزرو یا پرداخت نیست. زمان و تجهیزات را در پنل مشتری
            انتخاب کنید؛ مبلغ نهایی هنگام ثبت سفارش محاسبه می‌شود.
          </p>
          <Link
            className={styles.primary}
            href={`/customer/?venue=${encodeURIComponent(venueId)}`}
          >
            ادامهٔ رزرو در پنل مشتری
          </Link>
        </aside>
      </div>
    </>
  );
}

export function VenueSchedule({ venueId }: { venueId: string }) {
  const [day, setDay] = useState("");
  const [today, setToday] = useState("");
  useEffect(() => {
    const current = dateKey(new Date());
    setToday(current);
    setDay(current);
  }, []);
  const valid = validDay(day) && day >= today;
  return (
    <section className={styles.section} aria-labelledby="venue-schedule-title">
      <h2 id="venue-schedule-title">
        <CalendarDays size={23} aria-hidden="true" /> تقویم سالن و برآورد هزینه
      </h2>
      <div className={styles.dayPicker}>
        <label>
          روز مورد نظر (میلادی)
          <input
            type="date"
            min={today || undefined}
            value={day}
            onChange={(event) => setDay(event.target.value)}
          />
        </label>
        {valid && (
          <p>
            {date(`${day}T12:00:00Z`, {
              weekday: "long",
              year: "numeric",
              month: "long",
              day: "numeric",
            })}
          </p>
        )}
      </div>
      {!day ? (
        <p className={styles.scheduleHint}>
          برای دیدن زمان‌ها یک روز انتخاب کنید.
        </p>
      ) : !valid ? (
        <p role="alert" className={styles.scheduleHint}>
          تاریخ معتبر از امروز به بعد انتخاب کنید.
        </p>
      ) : (
        <ScheduleDay key={`${venueId}:${day}`} venueId={venueId} day={day} />
      )}
    </section>
  );
}
