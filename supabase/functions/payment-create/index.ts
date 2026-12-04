import { createClient } from "npm:@supabase/supabase-js@2";
import {
  assertZarinPalEnvironment,
  gateway,
  type GatewayName,
} from "../_shared/gateways.ts";

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers":
    "authorization, x-client-info, apikey, content-type",
};

function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...cors, "Content-Type": "application/json" },
  });
}

function required(value: unknown, name: string) {
  if (typeof value !== "string" || !value.trim())
    throw new Error(`${name} الزامی است.`);
  return value.trim();
}

Deno.serve(async (request) => {
  if (request.method === "OPTIONS")
    return new Response("ok", { headers: cors });
  if (request.method !== "POST")
    return response({ error: "Method not allowed" }, 405);
  try {
    const authorization = request.headers.get("Authorization");
    if (!authorization)
      return response({ error: "ورود به حساب الزامی است." }, 401);
    const body = (await request.json()) as {
      paymentId?: string;
      gateway?: GatewayName;
    };
    const paymentId = required(body.paymentId, "paymentId");
    if (!["saman", "zarinpal"].includes(body.gateway ?? ""))
      return response({ error: "درگاه نامعتبر است." }, 400);
    const gatewayName: GatewayName =
      body.gateway === "saman" ? "saman" : "zarinpal";
    const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
    const publicKey =
      Deno.env.get("SUPABASE_ANON_KEY") ??
      Deno.env.get("SUPABASE_PUBLISHABLE_KEY") ??
      "";
    const serviceKey =
      Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ??
      Deno.env.get("SUPABASE_SECRET_KEY") ??
      "";
    if (!supabaseUrl || !publicKey || !serviceKey)
      throw new Error("تنظیمات سرویس پرداخت کامل نیست.");

    // User client enforces RLS for ownership; the service client is used only
    // after that check to persist the gateway authority securely.
    const userClient = createClient(supabaseUrl, publicKey, {
      global: { headers: { Authorization: authorization } },
    });
    const { data: auth, error: authError } = await userClient.auth.getUser();
    if (authError || !auth.user)
      return response({ error: "ورود معتبر الزامی است." }, 401);
    const { data: payment, error: paymentError } = await userClient
      .from("payments")
      .select(
        "id,organization_id,booking_id,customer_id,amount,status,provider,provider_reference,checkout_started_at,metadata",
      )
      .eq("id", paymentId)
      .single();
    if (paymentError || !payment)
      return response({ error: "تراکنش پیدا نشد." }, 404);
    if (payment.status === "verified")
      return response({ error: "این تراکنش قبلاً تأیید شده است." }, 409);
    if (payment.status !== "pending")
      return response({ error: "وضعیت تراکنش قابل پرداخت نیست." }, 409);
    if (
      payment.provider !== gatewayName &&
      (payment.checkout_started_at || payment.provider_reference)
    )
      return response(
        { error: "درگاه انتخاب‌شده با تراکنش آغازشده همخوانی ندارد." },
        409,
      );

    if (
      payment.metadata?.redirect &&
      payment.metadata?.authority &&
      gatewayName === "zarinpal"
    ) {
      assertZarinPalEnvironment(payment.metadata);
      const authority = encodeURIComponent(payment.metadata.authority);
      const host =
        payment.metadata.sandbox === "true"
          ? "https://sandbox.zarinpal.com"
          : "https://www.zarinpal.com";
      return response({
        paymentId: payment.id,
        gateway: gatewayName,
        amount: payment.amount,
        redirect: { method: "GET", action: host + "/pg/StartPay/" + authority },
      });
    }
    const callbackUrl = `${supabaseUrl}/functions/v1/payment-callback?payment_id=${encodeURIComponent(payment.id)}&gateway=${gatewayName}`;
    const adapter = gateway(gatewayName);
    const admin = createClient(supabaseUrl, serviceKey, {
      auth: { autoRefreshToken: false, persistSession: false },
    });
    const { data: claimed, error: claimError } = await admin.rpc(
      "claim_payment_checkout",
      { p_payment_id: payment.id },
    );
    if (claimError) throw claimError;
    if (!claimed)
      return response(
        {
          error:
            "این پرداخت قبلاً آغاز شده یا بسته شده است؛ وضعیت آن باید بررسی شود.",
        },
        409,
      );
    const created = await adapter.create({
      amount: Number(payment.amount),
      orderId: payment.id,
      callbackUrl,
      description: `پرداخت ای‌سالن برای تراکنش ${payment.id.slice(0, 8)}`,
    });

    const { error: updateError } = await admin
      .from("payments")
      .update({
        provider: gatewayName,
        provider_reference: created.providerReference,
        metadata: {
          ...created.metadata,
          callbackUrl,
          redirect: created.redirect,
        },
      })
      .eq("id", payment.id)
      .eq("status", "pending")
      .select("id")
      .single();
    if (updateError) throw updateError;
    return response({
      paymentId: payment.id,
      gateway: gatewayName,
      amount: payment.amount,
      redirect: created.redirect,
    });
  } catch (error) {
    return response(
      {
        error:
          "شروع پرداخت انجام نشد یا نتیجه آن نامشخص است. تنظیمات درگاه و وضعیت تراکنش را بررسی کنید.",
      },
      400,
    );
  }
});
