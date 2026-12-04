import { createClient } from "npm:@supabase/supabase-js@2";
import { gateway, type GatewayName } from "../_shared/gateways.ts";

function escapeHtml(value: string) {
  return value.replace(
    /[&<>"']/g,
    (char) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        char
      ]!,
  );
}
function html(title: string, message: string, ok: boolean) {
  title = escapeHtml(title);
  message = escapeHtml(message);
  const color = ok ? "#39734e" : "#a34f4b";
  return new Response(
    `<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title}</title><style>body{font-family:Tahoma,sans-serif;background:#f5faf6;color:#23382d;display:grid;place-items:center;min-height:100vh;margin:0}.card{background:#fff;border:1px solid #dfe9e1;border-radius:16px;padding:32px;max-width:440px;text-align:center;box-shadow:0 15px 50px #1f49301a}h1{color:${color};font-size:22px}p{line-height:2;color:#63736a}a{display:inline-block;background:#28634e;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none;margin-top:12px}</style><main class="card"><h1>${title}</h1><p>${message}</p><a href="${escapeHtml(Deno.env.get("PUBLIC_APP_URL") ?? "/")}">بازگشت به ای‌سالن</a></main></html>`,
    { headers: { "Content-Type": "text/html; charset=utf-8" } },
  );
}

Deno.serve(async (request) => {
  try {
    if (!["GET", "POST"].includes(request.method))
      return new Response("Method not allowed", { status: 405 });
    const url = new URL(request.url);
    const paymentId = url.searchParams.get("payment_id");
    if (!["zarinpal", "saman"].includes(url.searchParams.get("gateway") ?? ""))
      return html(
        "درگاه نامعتبر است",
        "اطلاعات برگشت پرداخت معتبر نیست.",
        false,
      );
    const gatewayName: GatewayName =
      url.searchParams.get("gateway") === "saman" ? "saman" : "zarinpal";
    if (!paymentId)
      return html("شناسه تراکنش ناقص است", "پرداخت قابل شناسایی نیست.", false);
    const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
    const serviceKey =
      Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ??
      Deno.env.get("SUPABASE_SECRET_KEY") ??
      "";
    if (!supabaseUrl || !serviceKey)
      return html("تنظیمات ناقص است", "سرویس تأیید پرداخت آماده نیست.", false);
    const admin = createClient(supabaseUrl, serviceKey, {
      auth: { autoRefreshToken: false, persistSession: false },
    });
    const { data: payment, error: paymentError } = await admin
      .from("payments")
      .select("id,amount,status,provider,provider_reference,metadata")
      .eq("id", paymentId)
      .single();
    if (paymentError || !payment)
      return html(
        "تراکنش پیدا نشد",
        "این پرداخت در ای‌سالن ثبت نشده است.",
        false,
      );
    if (payment.provider !== gatewayName || !payment.provider_reference)
      return html(
        "اطلاعات پرداخت همخوانی ندارد",
        "شناسه درگاه برای این تراکنش معتبر نیست.",
        false,
      );
    if (!["pending", "verified"].includes(payment.status))
      return html(
        "سفارش بسته شده است",
        "این سفارش قابل تأیید نیست؛ برای بررسی پرداخت با پشتیبانی تماس بگیرید.",
        false,
      );
    if (payment.status === "verified")
      return html(
        "پرداخت قبلاً تأیید شده است",
        "تراکنش شما قبلاً با موفقیت ثبت شده است.",
        true,
      );
    const form = request.method === "POST" ? await request.formData() : null;
    const callback: Record<string, string> = {};
    for (const [key, value] of url.searchParams.entries())
      callback[key] = value;
    if (form)
      for (const [key, value] of form.entries())
        if (typeof value === "string") callback[key] = value;
    if (gatewayName === "saman") {
      if (
        !callback.RefNum ||
        callback.ResNum !== payment.id ||
        callback.Token !== payment.metadata?.token ||
        String(callback.TerminalId) !== String(payment.metadata?.terminalId)
      )
        return html(
          "مرجع همخوانی ندارد",
          "اطلاعات برگشت سامان با سفارش یکسان نیست.",
          false,
        );
    }
    const adapter = gateway(gatewayName);
    const verification = await adapter.verify({
      amount: Number(payment.amount),
      providerReference: payment.provider_reference ?? "",
      metadata: (payment.metadata ?? {}) as Record<string, string>,
      callback,
    });
    if (!verification.verified)
      return html("پرداخت تأیید نشد", verification.message, false);
    // Never persist browser-supplied references before the acquirer proves them.
    // Retain a verified SEP reference so payment-status can retry a failed DB commit.
    if (gatewayName === "saman") {
      const { error: bindingError } = await admin
        .from("payments")
        .update({
          metadata: {
            ...payment.metadata,
            refNum: verification.providerReference,
          },
        })
        .eq("id", payment.id)
        .eq("status", "pending")
        .eq("provider_reference", payment.provider_reference);
      if (bindingError) throw bindingError;
    }
    const { error: verifyError } = await admin.rpc("verify_payment_webhook", {
      p_payment_id: payment.id,
      p_provider_reference: verification.providerReference,
      p_amount: payment.amount,
    });
    if (verifyError) throw verifyError;
    return html(
      "پرداخت موفق بود",
      "پرداخت با موفقیت تأیید شد و رسید شما در ای‌سالن ثبت شد.",
      true,
    );
  } catch (error) {
    return html(
      "خطا در تأیید پرداخت",
      "نتیجه پرداخت هنوز مشخص نیست. از پرداخت دوباره خودداری کنید و با شناسه تراکنش از پشتیبانی پیگیری کنید.",
      false,
    );
  }
});
