"use client";
import { useState } from "react";
import Link from "next/link";
import { ArrowLeft, Building2 } from "lucide-react";
import { supabase } from "@/lib/supabase";
import { authSchema } from "@/lib/validation";

function loginDestination(search: URLSearchParams) {
  if (search.getAll("next").length !== 1 || search.get("next") !== "customer")
    return "/dashboard/";
  const selections = ["venue", "event"].flatMap((key) =>
    search.getAll(key).map((id) => [key, id] as const),
  );
  if (selections.length !== 1) return "/customer/";
  const [[key, id]] = selections;
  const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
  return uuid.test(id)
    ? `/customer/?${new URLSearchParams({ [key]: id })}`
    : "/customer/";
}

export function AuthForm() {
  const [signup, setSignup] = useState(false),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setMessage("");
    if (!supabase) {
      setMessage(
        "اتصال پایگاه داده تنظیم نشده است. آدرس و کلید عمومی Supabase را در تنظیمات پروژه وارد کنید.",
      );
      return;
    }
    const form = new FormData(e.currentTarget);
    const parsed = authSchema.safeParse(Object.fromEntries(form));
    if (!parsed.success) {
      setMessage(parsed.error.issues[0].message);
      return;
    }
    setBusy(true);
    try {
      const destination = loginDestination(
        new URLSearchParams(window.location.search),
      );
      const confirmation = new URL("/login/", window.location.origin);
      if (destination.startsWith("/customer/")) {
        confirmation.searchParams.set("next", "customer");
        const selection = new URL(destination, window.location.origin)
          .searchParams;
        selection.forEach((id, kind) =>
          confirmation.searchParams.set(kind, id),
        );
      }
      const { error } = signup
        ? await supabase.auth.signUp({
            ...parsed.data,
            options: {
              data: { full_name: form.get("full_name") },
              emailRedirectTo: confirmation.href,
            },
          })
        : await supabase.auth.signInWithPassword(parsed.data);
      if (error) throw error;
      if (signup)
        setMessage("حساب ساخته شد. برای تأیید حساب، ایمیل خود را بررسی کنید.");
      else window.location.assign(destination);
    } catch {
      setMessage("عملیات انجام نشد. اطلاعات ورود و اتصال خود را بررسی کنید.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="auth-page">
      <div className="auth-card">
        <Link href="/" className="brand">
          <span className="brand-mark">
            <Building2 />
          </span>
          <b dir="ltr">
            e Salon<span>مدیریت رویداد و سالن</span>
          </b>
        </Link>
        <h1>{signup ? "به ای‌سالن خوش آمدید" : "ورود به فضای کاری"}</h1>
        <p className="muted">رویدادهای بهتر، با مدیریت ساده‌تر</p>
        <form onSubmit={submit}>
          {signup && (
            <label>
              نام و نام خانوادگی
              <input
                name="full_name"
                required
                maxLength={100}
                autoComplete="name"
              />
            </label>
          )}
          <label>
            ایمیل
            <input
              type="email"
              name="email"
              required
              dir="ltr"
              autoComplete="email"
              placeholder="you@company.com"
            />
          </label>
          <label>
            رمز عبور
            <input
              type="password"
              name="password"
              required
              minLength={8}
              dir="ltr"
              autoComplete={signup ? "new-password" : "current-password"}
            />
          </label>
          <button className="primary" disabled={busy}>
            {busy ? "لطفاً صبر کنید…" : signup ? "ساخت حساب" : "ورود به حساب"}
          </button>
        </form>
        {message && (
          <p role="status" className="notice">
            {message}
          </p>
        )}
        <button
          className="text-button"
          onClick={() => {
            setSignup(!signup);
            setMessage("");
          }}
        >
          {signup ? "حساب دارید؟ وارد شوید" : "حساب ندارید؟ ثبت‌نام کنید"}
        </button>
        <Link href="/dashboard/" className="demo-link">
          مشاهده فضای کاری <ArrowLeft size={16} />
        </Link>
      </div>
      <div className="auth-art">
        <span className="eyebrow">E SALON / WORKSPACE</span>
        <h2>
          همه‌چیز برای
          <br />
          یک رویداد به‌یادماندنی.
        </h2>
        <p>از اولین رزرو تا آخرین مهمان، کنار شما هستیم.</p>
        <Building2 size={160} strokeWidth={0.7} />
      </div>
    </main>
  );
}
