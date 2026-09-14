export function dataError(error: unknown): string {
  const code =
    error && typeof error === "object" && "code" in error
      ? String(error.code)
      : "";
  switch (code) {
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
  return "ارتباط با پایگاه داده انجام نشد. اتصال اینترنت را بررسی و دوباره تلاش کنید.";
}
