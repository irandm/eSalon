import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { ArrowLeft, MapPin, Building2 } from "lucide-react";
import s from "../landing.module.css";
import d from "./yasuj.module.css";

export const metadata: Metadata = {
  title: "معرفی سالن‌های یاسوج | ای‌سالن",
  description: "آشنایی با سه سالن همایش و مراسم در یاسوج. در این بخش رزرو انجام نمی‌شود.",
};
const venues = [
  { title:"سالن اجتماعات هتل پارسیان یاسوج", kind:"همایش و جلسه", address:"یاسوج، بلوار نماز، روبه‌روی تپهٔ پارک ساحلی", description:"سالن اجتماعات یک هتل در یاسوج. ظرفیت و شرایط برگزاری را مستقیماً از هتل استعلام کنید.", image:"/yasuj/parsian.webp", source:"https://t.me/s/parsianyasujhotel1", phone:"07433323470", display:"۰۷۴ ۳۳۳۲ ۳۴۷۰" },
  { title:"تالار ستاره شهر", kind:"تالار مراسم", address:"یاسوج، کد مکانی JJR3+PJ3", description:"تالار پذیرایی در یاسوج برای بررسی به‌عنوان گزینهٔ برگزاری مراسم.", image:"/yasuj/setareh.webp", source:"https://mail.senfyab.com/12032", phone:"07433321408", display:"۰۷۴ ۳۳۳۲ ۱۴۰۸" },
  { title:"تالار پذیرایی بلوط", kind:"تالار مراسم", address:"یاسوج، بنسنجان", description:"تالار پذیرایی در بنسنجان یاسوج. دربارهٔ چیدمان و شرایط استفاده با مجموعه هماهنگ کنید.", image:"/yasuj/balout.webp", source:"https://www.bia2aroosi.com/54530/تالار-بلوط", phone:"09173411129", display:"۰۹۱۷ ۳۴۱ ۱۱۲۹" },
];
export default function YasujVenues() {
  return <main className={s.page} dir="rtl">
    <header className={s.header}><Link className={s.brand} href="/" aria-label="ای‌سالن، خانه"><span className={s.brandIcon}><Building2 size={22} aria-hidden="true"/></span>ای‌سالن</Link><nav aria-label="منوی اصلی"><Link href="/discover/?kind=venue">فهرست رزرو</Link><Link href="/discover/?kind=event">رویدادها</Link></nav><Link className={s.login} href="/login/">ورود به حساب</Link></header>
    <section className={d.wrap} aria-labelledby="yasuj-title">
      <Link href="/discover/?kind=venue" className={d.back}>→ بازگشت به فهرست سالن‌ها</Link>
      <p className={d.kicker}>راهنمای محلی ای‌سالن · یاسوج</p>
      <h1 id="yasuj-title">سالن‌های <em>یاسوج.</em></h1>
      <p className={d.lead}>از سالن همایش تا تالار مراسم؛ سه گزینه برای بررسی و تماس مستقیم.</p>
      <p className={d.notice}>این صفحه برای معرفی است. قیمت، ظرفیت و زمان خالی را از خود سالن بپرسید؛ ای‌سالن برای این سه مورد رزرو ثبت نمی‌کند.</p>
      <ul className={d.grid}>
        {venues.map(v=><li key={v.title}><article className={d.card}>
          <div className={d.image}><Image src={v.image} alt={`تصویرسازی مفهومی برای دستهٔ ${v.kind}، نه عکس واقعی سالن`} fill sizes="(max-width: 720px) 100vw, 33vw"/><span>تصویر نمونه، نه عکس سالن</span></div>
          <div className={d.body}><b className={d.tag}>{v.kind}</b><h2>{v.title}</h2><p className={d.address}><MapPin size={16} aria-hidden="true"/>{v.address}</p><p>{v.description}</p><div className={d.links}><a href={`tel:${v.phone}`}>تماس مستقیم <bdi dir="ltr">{v.display}</bdi></a><a href={v.source} rel="noreferrer">منبع <ArrowLeft size={14} aria-hidden="true"/></a></div></div>
        </article></li>)}
      </ul>
    </section>
    <footer className={s.footer}><Link href="/">ای‌سالن</Link><Link href="/discover/">بازگشت به کشف سالن‌ها و رویدادها ↙</Link></footer>
  </main>;
}
