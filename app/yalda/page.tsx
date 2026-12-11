import type { Metadata } from "next";
import Link from "next/link";
import s from "../landing.module.css";

export const metadata: Metadata = {
  title:"یلدا | ای‌سالن",
  description:"نمونهٔ صفحهٔ رویداد یلدا، همراه با راهنمای انتخاب فضا",
  robots:{index:false,follow:true}
};
export default function Yalda(){
  return <main className={s.page} dir="rtl">
    <header className={s.header}><Link className={s.brand} href="/">ای‌سالن</Link><nav aria-label="منوی رویداد"><Link href="/discover/?kind=venue">سالن‌ها</Link><Link href="/discover/?kind=event">رویدادها</Link></nav><Link className={s.login} href="/login/">ورود به حساب</Link></header>
    <div className={s.yaldaOuter}><Link className={s.outline} href="/#events">→ برگشت به رویدادها</Link></div>
    <section className={s.yaldaBanner}><div><span>نمونهٔ صفحهٔ اختصاصی رویداد</span><h1>یلدا، یک شب<br/>برای باهم‌بودن.</h1><p>از یک دورهمی صمیمی تا برنامه‌ای با اجرا و پذیرایی؛ این صفحه نمونهٔ معرفی یک برنامه در ای‌سالن است.</p><Link className={s.outline} href="/discover/?kind=venue">دیدن سالن‌ها ↙</Link></div><b aria-hidden="true">یلدا</b></section>
    <section className={s.newSection}><div className={s.newSectionHead}><div><p className={s.newKicker}>برای شب یلدا</p><h2>چه فضایی مناسب برنامه‌ات است؟</h2><p>نوع برنامه، تعداد مهمان‌ها و شیوهٔ پذیرایی را از اول مشخص کن.</p></div></div><div className={s.useCases}>
      <article><b>۰۱</b><h3>تعداد و چیدمان</h3><p>فضا را بر اساس تعداد مهمان‌ها، میزها و شیوهٔ نشستن انتخاب کن.</p></article>
      <article><b>۰۲</b><h3>اجرا و تجهیزات</h3><p>اگر موسیقی یا برنامهٔ زنده داری، دربارهٔ نور و صدای سالن بپرس.</p></article>
      <article><b>۰۳</b><h3>پذیرایی و دسترسی</h3><p>امکانات پذیرایی و مسیر رفت‌وآمد مهمان‌ها را پیش از هماهنگی بررسی کن.</p></article>
    </div><p className={s.catalogState}>این صفحه نمایشی است؛ تاریخ، مکان، هزینه یا فروش بلیت برای آن اعلام نشده است.</p></section>
    <footer className={s.footer}><Link href="/">ای‌سالن</Link><Link href="/discover/?kind=event">رویدادهای منتشرشده ↙</Link></footer>
  </main>;
}
