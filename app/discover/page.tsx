import type { Metadata } from "next";
import { ArrowLeft, Building2, Compass } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";
import { CatalogContent, CatalogLoading } from "./catalog-content";
import styles from "./discover.module.css";

export const metadata: Metadata = {
  title: "کشف سالن‌ها و رویدادها | e Salon",
  description:
    "در ای‌سالن سالن‌های قابل اجاره و رویدادهای پیش‌رو را بر اساس نام، شهر، ظرفیت و قیمت پیدا کنید.",
};

export default function DiscoverPage() {
  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <Link href="/" className={styles.brand}>
          <span className={styles.brandIcon}>
            <Building2 size={21} aria-hidden="true" />
          </span>
          <span>
            ای‌سالن{" "}
            <small lang="en" dir="ltr">
              e Salon
            </small>
          </span>
        </Link>
        <Link href="/customer/" className={styles.headerLink}>
          پنل مشتری <ArrowLeft size={16} aria-hidden="true" />
        </Link>
      </header>
      <main className={styles.main}>
        <section className={styles.hero} aria-labelledby="discover-title">
          <div>
            <p className={styles.eyebrow}>کشف سالن و رویداد</p>
            <h1 id="discover-title">برنامهٔ بعدی از اینجا شروع می‌شود</h1>
            <p className={styles.lead}>
              سالن متناسب با برنامه‌تان را پیدا کنید یا جزئیات یک رویداد پیش‌رو
              را ببینید.
            </p>
          </div>
          <Compass
            className={styles.compass}
            size={144}
            strokeWidth={0.75}
            aria-hidden="true"
          />
        </section>
        <Suspense fallback={<CatalogLoading />}>
          <CatalogContent />
        </Suspense>
        <p><Link className={styles.headerLink} href="/yasuj/">معرفی سالن‌های یاسوج، بدون رزرو <ArrowLeft size={16} aria-hidden="true" /></Link></p>
      </main>
      <footer className={styles.footer}>
        <span>ای‌سالن · رزرو و مدیریت رویداد</span>
        <Link href="/#guide">راهنمای شروع</Link>
      </footer>
    </div>
  );
}
