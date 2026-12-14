import type { Metadata } from "next";
import Link from "next/link";
import Image from "next/image";
import {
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
import { HomeCatalog } from "./home-catalog";
import { YasujDirectory } from "./yasuj/directory";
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
          <a href="#halls">سالن‌ها</a>
          <a href="#yasuj-directory">یاسوج</a>
          <a href="#spaces">فضاها</a>
          <a href="#events">رویدادها</a>
          <a href="#services">خدمات</a>
          <a href="#guide">راهنمای شروع</a>
          <a href="#organizers">برگزارکنندگان</a>
          <a href="#faq">پرسش‌های رایج</a>
        </nav>
        <Link className={s.login} href="/login/">
          ورود به حساب <ArrowUpLeft size={16} aria-hidden="true" />
        </Link>
      </header>

      <section className={s.newHero} id="main-content" aria-labelledby="hero-title">
        <div className={s.intro}>
          <p className={s.newKicker}>کهگیلویه و بویراحمد  /  زیرساخت رویداد</p>
          <h1 id="hero-title">هر رویداد،<br /><em>از یک فضا</em><br />شروع می‌شود.</h1>
          <p>از انتخاب سالن و اجاره تجهیزات تا بلیت، پذیرش و صدور گواهی؛ تمام مسیر برگزاری رویداد در ایسالن.</p>
          <form action="/discover/" className={s.homeSearch} role="search">
            <label className={s.visuallyHidden} htmlFor="home-kind">نوع جست‌وجو</label>
            <select id="home-kind" name="kind" defaultValue="venue"><option value="venue">سالن</option><option value="event">رویداد</option></select>
            <label className={s.visuallyHidden} htmlFor="home-q">نام یا شهر</label>
            <input id="home-q" name="q" maxLength={120} placeholder="نام سالن، یاسوج یا شهر…" />
            <button type="submit">جست‌وجو <ArrowLeft size={17} aria-hidden="true" /></button>
          </form>
          <div className={s.heroLinks}><Link href="/discover/?kind=venue">دیدن سالن‌ها</Link><Link href="/discover/?kind=event">دیدن رویدادها</Link><Link href="/dashboard/">پنل مدیریت</Link></div>
        </div>
        <div className={s.newPhoto}>
          <Image src="/landing/hero.webp" alt="تصویر مفهومی یک فضای فرهنگی با پلکان منحنی" fill priority sizes="(max-width: 720px) 100vw, 52vw" />
          <span>تصویر مفهومی فضای رویداد</span><div className={s.photoIndex} aria-hidden="true"><b>eSalon.</b><small>01 / THE SPACE</small></div>
        </div>
      </section>

      <div className={s.signatureStrip}><span>فضا / تجهیزات / رویداد</span><span>از یاسوج، برای رویدادهای شما</span><span dir="ltr">SPACE TO EXPERIENCE ↗</span></div>
      <HomeCatalog kind="venue" id="halls" title="فضای مناسب را پیدا کنید." description="سالن‌های منتشرشده، ظرفیت، امکانات و درخواست اجاره؛ همه در یک فهرست." />
      <YasujDirectory featured />
      <section className={s.newSection} id="spaces" aria-labelledby="spaces-title">
        <div className={s.newSectionHead}><div><p className={s.newKicker}>۰۲ / انتخاب فضا</p><h2 id="spaces-title">هر برنامه، فضای خودش.</h2><p>نوع برنامه را انتخاب کنید و فهرست فضاهای منتشرشده را ببینید.</p></div></div>
        <div className={s.useCases}>
          {[["سالن همایش","همایش","برای ارائه، سخنرانی و نشست جمعی"],["فضای کارگاه","کارگاه","برای آموزش و کار گروهی"],["استودیو","استودیو","برای ضبط و تولید محتوا"],["تالار مراسم","تالار","برای جشن و گردهمایی"],["فضای نمایشگاهی","نمایشگاه","برای معرفی و ارائه محصولات"],["سالن جلسات","جلسه","برای نشست‌های سازمانی"]].map(([label, query, desc], i) => <Link key={query} href={{pathname:"/discover/",query:{kind:"venue",q:query}}}><b>{["۰۱","۰۲","۰۳","۰۴","۰۵","۰۶"][i]}</b><h3>{label}</h3><p>{desc}</p><span aria-hidden="true">↙</span></Link>)}
        </div>
      </section>
      <HomeCatalog kind="event" id="events" title="رویدادها" description="رویدادهای منتشرشده را ببین و اگر بلیت در دسترس بود، از صفحهٔ همان رویداد اقدام کن." />
      <section id="services" className={s.servicePanel} aria-labelledby="services-title">
        <div className={s.serviceIntro}>
          <p className={s.eyebrow}>۰۳ / خدمات یکپارچه</p>
          <h2 id="services-title">یک رویداد.<br />یک پلتفرم.</h2>
          <p>برای هر مرحله از برگزاری، مسیر مشخصی داشته باشید؛ از انتخاب فضا تا گزارش پایانی.</p>
          <Link className={s.primary} href="/customer/">شروع برنامه‌ریزی <ArrowLeft size={18} aria-hidden="true" /></Link>
        </div>
        <div className={s.serviceRows}>
          {[
            ["۰۱","اجاره سالن و فضا","جست‌وجو، ظرفیت و زمان رزرو","/discover/?kind=venue"],
            ["۰۲","اجاره تجهیزات","تجهیزات قابل ارائه در پنل مشتری","/customer/"],
            ["۰۳","مدیریت رویداد و بلیت","تعریف رویداد و مدیریت ثبت‌نام","/dashboard/"],
            ["۰۴","پذیرش و حضور و غیاب","ثبت ورود شرکت‌کنندگان","/dashboard/"],
            ["۰۵","گواهی و گزارش","صدور گواهی حضور و گزارش رویداد","/dashboard/"]
          ].map(([n,title,desc,href]) => <Link key={n} href={href}><span>{n}</span><div><h3>{title}</h3><p>{desc}</p></div><ArrowUpLeft aria-hidden="true" size={22} /></Link>)}
        </div>
      </section>
      <div className={s.yaldaOuter}><Link className={s.outline} href="/yalda/">مشاهده نمونه صفحه رویداد یلدا ↙</Link></div>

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
        <p>یاسوج، مرکز رشد آزادان<br />رزرو سالن، تجهیزات و مدیریت رویداد</p>
        <nav aria-label="پیوندهای پایین صفحه">
          <Link href="/customer/">پنل مشتری</Link>
          <Link href="/dashboard/">پنل مدیریت</Link>
          <a href="#faq">راهنما</a>
        </nav>
      </footer>
    </main>
  );
}
