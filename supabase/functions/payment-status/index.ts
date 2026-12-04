import { createClient } from "npm:@supabase/supabase-js@2";
import { gateway } from "../_shared/gateways.ts";
const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers":
    "authorization, apikey, content-type, x-client-info",
};
const result = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { ...cors, "Content-Type": "application/json" },
  });
Deno.serve(async (request) => {
  if (request.method === "OPTIONS") return result({});
  if (request.method !== "POST")
    return result({ error: "Method not allowed" }, 405);
  try {
    const authorization = request.headers.get("Authorization");
    if (!authorization) return result({ error: "ورود لازم است." }, 401);
    const url = Deno.env.get("SUPABASE_URL")!;
    const user = createClient(
      url,
      (Deno.env.get("SUPABASE_ANON_KEY") ||
        Deno.env.get("SUPABASE_PUBLISHABLE_KEY"))!,
      { global: { headers: { Authorization: authorization } } },
    );
    const { data: auth, error: authError } = await user.auth.getUser();
    if (authError || !auth.user)
      return result({ error: "نشست معتبر نیست." }, 401);
    const { paymentId } = await request.json();
    if (typeof paymentId !== "string")
      return result({ error: "شناسه تراکنش الزامی است." }, 400);
    const { data: p, error } = await user
      .from("payments")
      .select("*")
      .eq("id", paymentId)
      .single();
    if (error || !p) return result({ error: "تراکنش پیدا نشد." }, 404);
    if (p.status !== "pending") return result({ status: p.status });
    const reference =
      p.provider === "zarinpal" ? p.metadata?.authority : p.metadata?.refNum;
    if (!reference)
      return result({
        status: "pending",
        message:
          "مرجع تأیید درگاه هنوز دریافت نشده است؛ بررسی پشتیبانی لازم است.",
      });
    if (!["zarinpal", "saman"].includes(p.provider))
      return result({ status: "pending", message: "درگاه مشخص نیست." });
    const verified = await gateway(p.provider).verify({
      amount: Number(p.amount),
      providerReference: reference,
      metadata: p.metadata ?? {},
      callback: { RefNum: reference },
    });
    if (!verified.verified)
      return result({
        status: "pending",
        message: "پرداخت هنوز تأیید نشده است. ظرفیت سفارش حفظ شده است.",
      });
    const admin = createClient(
      url,
      (Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ||
        Deno.env.get("SUPABASE_SECRET_KEY"))!,
      { auth: { persistSession: false, autoRefreshToken: false } },
    );
    const { error: saveError } = await admin.rpc("verify_payment_webhook", {
      p_payment_id: p.id,
      p_amount: p.amount,
      p_provider_reference: verified.providerReference,
    });
    if (saveError) throw saveError;
    return result({ status: "verified", message: "پرداخت تأیید شد." });
  } catch {
    return result(
      {
        error:
          "استعلام نتیجه نداد؛ از پرداخت دوباره خودداری کنید و مجدداً وضعیت را بررسی کنید.",
      },
      503,
    );
  }
});
