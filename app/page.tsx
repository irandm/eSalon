import type { Metadata } from "next";
import Link from "next/link";
import Image from "next/image";
import {
  ArrowDownLeft,
  ArrowLeft,
  ArrowUpLeft,
  Building2,
  CalendarDays,
  ChartNoAxesColumnIncreasing,
  ChevronDown,
  ScanLine,
  Ticket,
  UsersRound,
} from "lucide-react";
import { RouteGuide } from "./route-guide";
import s from "./landing.module.css";

export const metadata: Metadata = {
  title: "ای‌سالن | رزرو سالن، بلیت و مدیریت رویداد",
  description:
    "سالن و تجهیزات رزرو کنید، برای رویداد بلیت بگیرید و از برنامه‌ریزی تا پذیرش، رویدادتان را مدیریت کنید.",
};

const features = [
  {
    icon: Building2,
    title: "سالن و تجهیزات",
    text: "ظرفیت، امکانات و تجهیزات را کنار هم ببینید و برای بازهٔ موردنیاز درخواست اجاره ثبت کنید.",
  },
  {
    icon: Ticket,
    title: "رویداد و بلیت",
    text: "برای شرکت در رویداد، نوع بلیت را انتخاب کنید و بلیت صادرشده را در حساب خود ببینید.",
  },
  {
    icon: ScanLine,
    title: "پذیرش با QR",
    text: "اپراتور مجاز با اسکن بلیت یا وارد کردن کد، ورود شرکت‌کننده را ثبت می‌کند.",
  },
];

const organizerSteps = [
  {
    icon: CalendarDays,
    title: "فضا و برنامه را آماده کنید",
    text: "سالن، ظرفیت، تجهیزات و زمان‌های قابل رزرو را تعریف کنید. برای هر رویداد تاریخ و نوع بلیت را مشخص کنید.",
  },
  {
    icon: UsersRound,
    title: "مسئولیت‌ها را به تیم بسپارید",
    text: "با نقش‌های مدیریت و پذیرش، مشخص کنید هر عضو تیم به کدام کارها دسترسی دارد.",
  },
  {
    icon: ChartNoAxesColumnIncreasing,
    title: "از پذیرش تا گزارش را پیگیری کنید",
    text: "ورود را ثبت کنید، گزارش حضور را ببینید و برای شرکت‌کنندگان حاضر گواهی صادر کنید.",
  },
];

const faq = [
  [
    "برای رزرو سالن از کجا شروع کنم؟",
    "پنل مشتری را باز کنید و سالن دلخواه را انتخاب کنید. برای ثبت درخواست، وارد حساب شوید و زمان و تجهیزات را مشخص کنید.",
  ],
  [
    "ثبت درخواست یعنی رزرو قطعی شده است؟",
    "وضعیت نهایی را در بخش رزروهای پنل مشتری ببینید. درخواست ممکن است تا بررسی یا تکمیل مراحل رزرو در انتظار بماند.",
  ],
  [
    "بلیت را کجا پیدا کنم؟",
    "پس از صدور، بلیت در حساب مشتری نمایش داده می‌شود. کد QR بلیت را برای پذیرش روز رویداد همراه داشته باشید.",
  ],
  [
    "برای ثبت سالن یا ساخت رویداد چه حسابی لازم است؟",
    "از پنل مدیریت وارد شوید. برای مدیریت سالن یا رویداد باید در فضای کاری سازمان، نقش مناسب داشته باشید.",
  ],
  [
    "درگاه بانکی فعال است؟",
    "پرداخت بانکی هنوز فعال نشده است. اگر رویدادی بلیت رایگان داشته باشد، می‌توانید آن را از پنل مشتری دریافت کنید.",
  ],
];

export default function Page() {
  return (
    <main className={s.page} dir="rtl">
      <a className={s.skip} href="#main-content">
        رفتن به محتوای اصلی
      </a>
      <header className={s.header}>
        <Link href="/" className={s.brand} aria-label="ای‌سالن، صفحهٔ اصلی">
          <span className={s.brandIcon}>
            <Building2 size={22} aria-hidden="true" />
          </span>
          <span>
            ای‌سالن <small>e Salon</small>
          </span>
        </Link>
        <nav aria-label="منوی اصلی">
          <Link href="/discover/">سالن‌ها و رویدادها</Link>
          <a href="#guide">راهنمای شروع</a>
          <a href="#organizers">برگزارکنندگان</a>
          <a href="#faq">پرسش‌های رایج</a>
        </nav>
        <Link className={s.login} href="/login/">
          ورود به حساب <ArrowUpLeft size={16} aria-hidden="true" />
        </Link>
      </header>

      <section
        className={s.hero}
        id="main-content"
        aria-labelledby="hero-title"
      >
        <Image
          className={s.heroImage}
          src="/e-salon-auditorium.jpg"
          alt=""
          fill
          priority
          sizes="100vw"
        />
        <div className={s.heroContent}>
          <p className={s.kicker}>
            <span /> رزرو سالن و مدیریت رویداد
          </p>
          <h1 id="hero-title">
            رویداد بعدی‌تان
            <br />
            از <em>اینجا</em> شروع می‌شود.
          </h1>
          <p className={s.lead}>
            فضای مناسب را پیدا کنید، برای رویداد بلیت بگیرید یا از برنامه‌ریزی
            تا پذیرش، رویدادتان را مدیریت کنید.
          </p>
          <div className={s.actions}>
            <Link className={s.primary} href="/discover/">
              دیدن سالن‌ها و رویدادها <ArrowLeft size={18} aria-hidden="true" />
            </Link>
            <Link className={s.heroSecondary} href="/dashboard/">
              پنل مدیریت
            </Link>
          </div>
          <a href="#guide" className={s.jump}>
            برای شروع راهنما را ببینید{" "}
            <ArrowDownLeft size={17} aria-hidden="true" />
          </a>
        </div>
        <span className={s.imageCredit}>تصویر مفهومی فضای رویداد</span>
      </section>

      <section className={s.features} aria-label="امکانات ای‌سالن">
        {features.map(({ icon: Icon, title, text }) => (
          <article key={title}>
            <span className={s.featureIcon}>
              <Icon size={24} aria-hidden="true" />
            </span>
            <div>
              <h2>{title}</h2>
              <p>{text}</p>
            </div>
          </article>
        ))}
      </section>

      <section id="guide" className={s.guide} aria-labelledby="guide-title">
        <div className={s.sectionHeading}>
          <p className={s.eyebrow}>۰۱ / راهنمای شروع</p>
          <h2 id="guide-title">مسیر مناسب خودتان را انتخاب کنید</h2>
          <p>
            با انتخاب هدف، مراحل انجام کار و لینک ورود به پنل مربوط را ببینید.
          </p>
        </div>
        <RouteGuide />
      </section>

      <section
        className={s.organizers}
        id="organizers"
        aria-labelledby="organizers-title"
      >
        <div>
          <p className={s.eyebrow}>۰۲ / پنل برگزارکننده</p>
          <h2 id="organizers-title">
            از تقویم سالن
            <br />
            تا گزارش حضور
          </h2>
          <p>
            برنامه، تجهیزات، بلیت و پذیرش را در فضای کاری سازمانتان مدیریت کنید.
          </p>
          <Link className={s.primary} href="/dashboard/">
            باز کردن پنل مدیریت <ArrowLeft size={18} aria-hidden="true" />
          </Link>
        </div>
        <ol>
          {organizerSteps.map(({ icon: Icon, title, text }) => (
            <li key={title}>
              <span>
                <Icon size={22} aria-hidden="true" />
              </span>
              <div>
                <h3>{title}</h3>
                <p>{text}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className={s.faq} id="faq" aria-labelledby="faq-title">
        <div className={s.sectionHeading}>
          <p className={s.eyebrow}>۰۳ / پیش از شروع</p>
          <h2 id="faq-title">پرسش‌های رایج</h2>
          <p>پاسخ سؤال‌های مربوط به رزرو، ورود و دریافت بلیت.</p>
        </div>
        <div>
          {faq.map(([question, answer]) => (
            <details key={question}>
              <summary>
                {question}
                <ChevronDown size={18} aria-hidden="true" />
              </summary>
              <p>{answer}</p>
            </details>
          ))}
        </div>
      </section>

      <footer className={s.footer}>
        <Link href="/" className={s.brand}>
          <span className={s.brandIcon}>
            <Building2 size={22} aria-hidden="true" />
          </span>
          <span>
            ای‌سالن <small>e Salon</small>
          </span>
        </Link>
        <p>رزرو، بلیت و مدیریت رویداد</p>
        <nav aria-label="پیوندهای پایین صفحه">
          <Link href="/customer/">پنل مشتری</Link>
          <Link href="/dashboard/">پنل مدیریت</Link>
          <a href="#faq">راهنما</a>
        </nav>
      </footer>
    </main>
  );
}
