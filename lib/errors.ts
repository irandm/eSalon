export function dataError(error: unknown): string {
  const message =
    error && typeof error === "object" && "message" in error
      ? String(error.message).toLowerCase()
      : "";
  const status =
    error && typeof error === "object" && "status" in error
      ? Number(error.status)
      : 0;
  if (message.includes("payment requires reconciliation"))
    return "پرداخت شروع شده یا تأیید شده است؛ پیش از لغو سفارش باید وضعیت پرداخت بررسی شود.";
  if (message.includes("reservation expired"))
    return "مهلت این رزرو تمام شده است. فهرست را تازه‌سازی و رزرو جدیدی ثبت کنید.";
  if (message.includes("not enough tickets"))
    return "ظرفیت باقی‌مانده این نوع بلیت کافی نیست. تعداد کمتری انتخاب کنید.";
  if (message.includes("organization must keep one owner"))
    return "سازمان باید حداقل یک مالک داشته باشد. ابتدا مالک دیگری تعیین کنید.";
  if (message.includes("invalid rental time"))
    return "زمان اجاره باید در آینده و حداکثر هفت روز باشد؛ پایان باید بعد از شروع باشد.";
  if (message.includes("user not found; ask them to register first"))
    return "این کاربر هنوز ثبت‌نام نکرده است. ابتدا باید حساب کاربری بسازد.";
  if (
    status === 401 ||
    message.includes("jwt") ||
    message.includes("refresh token")
  )
    return "نشست ورود شما منقضی شده است. دوباره وارد شوید.";
  if (
    message.includes("failed to fetch") ||
    message.includes("networkerror") ||
    message.includes("network request failed") ||
    message.includes("load failed")
  )
    return "دسترسی مرورگر به Supabase برقرار نشد. اتصال اینترنت و آدرس Supabase را بررسی کنید.";
  const code =
    error && typeof error === "object" && "code" in error
      ? String(error.code)
      : "";
  switch (code) {
    case "APP_ERROR":
      return String((error as { message: string }).message);
    case "42501":
      return "اجازه انجام این عملیات را در این سازمان ندارید.";
    case "23503":
      return "این سالن دارای رویداد، رزرو یا زمان مسدود است. ابتدا وابستگی‌ها را بررسی کنید یا سالن را غیرفعال کنید.";
    case "23P01":
      return "این بازه زمانی با رزرو یا زمان مسدود دیگری تداخل دارد.";
    case "23505":
      return "این اطلاعات قبلاً ثبت شده است.";
    case "23514":
    case "22023":
      return "اطلاعات واردشده با محدودیت‌های پایگاه داده سازگار نیست.";
    case "PGRST116":
      return "رکورد پیدا نشد یا تغییر کرده است. فهرست را دوباره بارگذاری کنید.";
    case "PGRST205":
    case "PGRST202":
    case "42P01":
      return "ساختار پایگاه داده آماده نیست. migrationهای پروژه را روی Supabase اجرا کنید.";
  }
  if (message && process.env.NODE_ENV !== "production")
    return `خطای فنی Supabase: ${message}`;
  return "انجام عملیات ممکن نشد. دوباره تلاش کنید؛ اگر خطا ادامه داشت با پشتیبانی تماس بگیرید.";
}
