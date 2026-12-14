# پیش‌نمایش مستقل ایسالن

این شاخه دو گزینه دارد:

- GitHub Pages: Settings → Pages → Deploy from a branch → feature/esalon-teal-landing → /docs → Save. فایل docs/index.html نسخه مستقل کاتالوگ است، نه کل Next.js. قبل از تغییر تنظیمات، مطمئن شوید Pages موجود یا دامنه سفارشی روی این ریپو فعال نیست.
- کل Next.js: در سرویس میزبانی، ریپوی irandm/eSalon و شاخه feature/esalon-teal-landing را به روش Git import متصل کنید. Node 22، pnpm 10.30.3، pnpm install --frozen-lockfile && pnpm build، خروجی out. برای پیش‌نمایش بدون دیتابیس هیچ متغیر Supabase وارد نکنید. netlify.toml آماده است. از AI Agent استفاده نکنید.

کاتالوگ عمومی با فهرست قابل رزرو متفاوت است. تصاویر قبلی مفهومی‌اند؛ گالری‌های واقعی فقط لینک شده‌اند. منابع تاریخی برچسب دارند.
