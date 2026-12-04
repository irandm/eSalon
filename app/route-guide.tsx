"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowLeft, Building2, CalendarDays, Ticket } from "lucide-react";
import s from "./landing.module.css";

const paths = [
  {
    label: "رزرو سالن",
    icon: Building2,
    href: "/discover/?kind=venue",
    action: "دیدن سالن‌ها",
    steps: [
      [
        "سالن را پیدا کنید",
        "سالن‌ها را مرور کنید و ظرفیت، امکانات و تجهیزات هر کدام را ببینید.",
      ],
      [
        "درخواست اجاره بدهید",
        "وارد حساب شوید و تاریخ شروع، پایان و تجهیزات موردنیازتان را وارد کنید.",
      ],
      [
        "نتیجه را پیگیری کنید",
        "درخواست و وضعیت آن را در بخش رزروهای پنل مشتری بررسی کنید.",
      ],
    ],
  },
  {
    label: "دریافت بلیت",
    icon: Ticket,
    href: "/discover/?kind=event",
    action: "رفتن به رویدادها",
    steps: [
      [
        "رویداد را انتخاب کنید",
        "رویدادهای منتشرشده را در فهرست عمومی مرور کنید و جزئیات برنامه را بخوانید.",
      ],
      [
        "سفارش بلیت ثبت کنید",
        "وارد حساب شوید و از میان انواع بلیت، گزینه و تعداد موردنیاز را انتخاب کنید.",
      ],
      [
        "بلیت را برای پذیرش نگه دارید",
        "بلیت صادرشده و کد QR را در حساب مشتری باز کنید تا روز رویداد آماده باشد.",
      ],
    ],
  },
  {
    label: "برگزاری رویداد",
    icon: CalendarDays,
    href: "/dashboard/",
    action: "رفتن به پنل مدیریت",
    steps: [
      [
        "فضای کاری را باز کنید",
        "وارد پنل مدیریت شوید و سازمان را انتخاب کنید. برای تغییرات به نقش مجاز نیاز دارید.",
      ],
      [
        "سالن، برنامه و بلیت را تعریف کنید",
        "سالن و ظرفیت را مشخص کنید، تاریخ برنامه و انواع بلیت را ثبت کنید و رویداد را منتشر کنید.",
      ],
      [
        "پذیرش و گزارش را مدیریت کنید",
        "تیم پذیرش ورود را با QR ثبت می‌کند. گزارش حضور و گواهی‌ها از پنل در دسترس‌اند.",
      ],
    ],
  },
];

export function RouteGuide() {
  const [selected, setSelected] = useState(0);
  const path = paths[selected];

  return (
    <div className={s.routeGuide}>
      <div className={s.pathOptions} role="group" aria-label="هدف شما">
        {paths.map(({ label, icon: Icon }, index) => (
          <button
            key={label}
            type="button"
            aria-pressed={index === selected}
            aria-controls="guide-steps"
            onClick={() => setSelected(index)}
          >
            <Icon size={19} aria-hidden="true" />
            {label}
          </button>
        ))}
      </div>
      <div id="guide-steps" className={s.pathBody} aria-live="polite">
        <ol className={s.steps}>
          {path.steps.map(([title, detail], index) => (
            <li key={title}>
              <span aria-hidden="true">{["۰۱", "۰۲", "۰۳"][index]}</span>
              <h3>{title}</h3>
              <p>{detail}</p>
            </li>
          ))}
        </ol>
        <Link className={s.pathLink} href={path.href}>
          {path.action} <ArrowLeft size={18} aria-hidden="true" />
        </Link>
      </div>
    </div>
  );
}
