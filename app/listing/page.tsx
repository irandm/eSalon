import type { Metadata } from "next";
import { Building2 } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";
import { ListingContent, ListingLoading } from "./listing-content";
import styles from "./listing.module.css";

export const metadata: Metadata = {
  title: "جزئیات سالن و رویداد | e Salon",
  description:
    "اطلاعات سالن، برنامهٔ رویداد و مسیر رزرو یا تهیهٔ بلیت در ای‌سالن.",
};

export default function ListingPage() {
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
        <nav aria-label="ناوبری صفحهٔ جزئیات">
          <Link href="/discover/">سالن‌ها و رویدادها</Link>
          <Link href="/">صفحهٔ اصلی</Link>
          <Link href="/customer/">پنل مشتری</Link>
        </nav>
      </header>
      <main id="listing-content" className={styles.main}>
        <Suspense fallback={<ListingLoading />}>
          <ListingContent />
        </Suspense>
      </main>
      <footer className={styles.footer}>
        <span>ای‌سالن · رزرو و مدیریت رویداد</span>
        <Link href="/#faq">راهنمای ای‌سالن</Link>
      </footer>
    </div>
  );
}
