import type { Venue, Event, Metrics, Booking } from "./types";
export const demoVenues: Venue[] = [
  {
    id: "v1",
    organization_id: "demo",
    name: "سالن همایش آفتاب",
    address: "تهران، خیابان ولیعصر، مجموعه آفتاب",
    capacity: 350,
    price: 12000000,
    facilities: ["پارکینگ", "سیستم صوتی", "ویدئو پروژکتور", "اینترنت"],
    images: [],
    active: true,
  },
  {
    id: "v2",
    organization_id: "demo",
    name: "سالن کنفرانس سپهر",
    address: "تهران، سعادت‌آباد، بلوار فرهنگ",
    capacity: 120,
    price: 6500000,
    facilities: ["سیستم صوتی", "اینترنت", "پذیرایی"],
    images: [],
    active: true,
  },
  {
    id: "v3",
    organization_id: "demo",
    name: "فضای رویداد چارسو",
    address: "تهران، خیابان جمهوری، مجتمع چارسو",
    capacity: 200,
    price: 8500000,
    facilities: ["پارکینگ", "پذیرایی", "ویدئو پروژکتور"],
    images: [],
    active: true,
  },
];
export const demoEvents: Event[] = [
  {
    id: "e1",
    organization_id: "demo",
    title: "همایش آینده کسب‌وکارهای دیجیتال",
    starts_at: "2026-09-13T09:00:00+03:30",
    ends_at: "2026-09-13T17:00:00+03:30",
    capacity: 350,
    status: "published",
    venue_id: "v1",
  },
  {
    id: "e2",
    organization_id: "demo",
    title: "کارگاه طراحی تجربه کاربری",
    starts_at: "2026-09-15T10:00:00+03:30",
    ends_at: "2026-09-15T14:00:00+03:30",
    capacity: 80,
    status: "published",
    venue_id: "v2",
  },
  {
    id: "e3",
    organization_id: "demo",
    title: "گردهمایی مدیران منابع انسانی",
    starts_at: "2026-09-18T16:00:00+03:30",
    ends_at: "2026-09-18T20:00:00+03:30",
    capacity: 200,
    status: "draft",
    venue_id: "v3",
  },
  {
    id: "e4",
    organization_id: "demo",
    title: "نشست تخصصی بازاریابی و برند",
    starts_at: "2026-09-21T09:00:00+03:30",
    ends_at: "2026-09-21T13:00:00+03:30",
    capacity: 120,
    status: "published",
    venue_id: "v2",
  },
];
export const demoMetrics: Metrics = {
  events: 24,
  bookings: 148,
  revenue: 86400000,
  attendance: 1248,
  series: [
    2400000, 4200000, 3400000, 5900000, 4300000, 7900000, 6300000, 9300000,
    7100000, 10500000, 8700000, 16400000,
  ],
};
export const demoBookings: Booking[] = [
  {
    id: "b1",
    venue_id: "v1",
    starts_at: "2026-09-13T09:00:00+03:30",
    ends_at: "2026-09-13T17:00:00+03:30",
    status: "confirmed",
  },
];
export const number = (n: number) => new Intl.NumberFormat("fa-IR").format(n);
export const date = (
  s: string,
  opts: Intl.DateTimeFormatOptions = { day: "numeric", month: "long" },
) =>
  new Intl.DateTimeFormat("fa-IR", { timeZone: "Asia/Tehran", ...opts }).format(
    new Date(s),
  );
