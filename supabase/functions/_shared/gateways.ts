export type GatewayName = "zarinpal" | "saman";

export type GatewayCreateInput = {
  amount: number;
  orderId: string;
  callbackUrl: string;
  description: string;
};

export type GatewayCreateResult = {
  providerReference: string;
  redirect: {
    method: "GET" | "POST";
    action: string;
    fields?: Record<string, string>;
  };
  metadata: Record<string, string>;
};

export type GatewayVerifyInput = {
  amount: number;
  providerReference: string;
  metadata: Record<string, string>;
  callback: Record<string, string>;
};

export type GatewayVerifyResult = {
  verified: boolean;
  providerReference: string;
  message: string;
};

const jsonHeaders = {
  "Content-Type": "application/json",
  Accept: "application/json",
};

async function gatewayFetch(url: string, options: RequestInit) {
  return fetch(url, { ...options, signal: AbortSignal.timeout(15000) });
}
async function readJson(response: Response) {
  const body = await response.text();
  try {
    return JSON.parse(body) as Record<string, unknown>;
  } catch {
    throw new Error(`درگاه پاسخ JSON معتبر برنگرداند (${response.status})`);
  }
}

function envBoolean(name: string) {
  return (Deno.env.get(name) ?? "").toLowerCase() === "true";
}

export function assertPaymentAmount(amount: number) {
  if (!Number.isSafeInteger(amount) || amount <= 0)
    throw new Error("مبلغ پرداخت معتبر نیست.");
}

export function assertZarinPalEnvironment(metadata: Record<string, unknown>) {
  // A deployment/configuration change must never turn a live order into a sandbox verification.
  if (metadata.sandbox !== String(envBoolean("ZARINPAL_SANDBOX"))) {
    throw new Error("محیط درگاه با زمان ایجاد پرداخت همخوانی ندارد.");
  }
}

export class ZarinPalGateway {
  readonly name = "zarinpal" as const;
  private readonly merchantId: string;
  private readonly sandbox: boolean;

  constructor() {
    this.merchantId = Deno.env.get("ZARINPAL_MERCHANT_ID") ?? "";
    this.sandbox = envBoolean("ZARINPAL_SANDBOX");
    if (!this.merchantId)
      throw new Error("کلید پذیرنده زرین‌پال تنظیم نشده است.");
  }

  private get apiBase() {
    return this.sandbox
      ? "https://sandbox.zarinpal.com/pg/v4"
      : "https://api.zarinpal.com/pg/v4";
  }

  async create(input: GatewayCreateInput): Promise<GatewayCreateResult> {
    assertPaymentAmount(input.amount);
    const response = await gatewayFetch(
      `${this.apiBase}/payment/request.json`,
      {
        method: "POST",
        headers: jsonHeaders,
        body: JSON.stringify({
          merchant_id: this.merchantId,
          amount: input.amount,
          description: input.description,
          callback_url: input.callbackUrl,
          metadata: {},
        }),
      },
    );
    const body = await readJson(response);
    const data = (body.data ?? {}) as Record<string, unknown>;
    const code = Number(data.code ?? -1);
    const authority =
      typeof data.authority === "string" ? data.authority.trim() : "";
    if (!response.ok || !authority || ![100, 101].includes(code)) {
      throw new Error(`زرین‌پال درخواست پرداخت را نپذیرفت (${code}).`);
    }
    return {
      providerReference: authority,
      redirect: {
        method: "GET",
        action: `${this.sandbox ? "https://sandbox.zarinpal.com" : "https://www.zarinpal.com"}/pg/StartPay/${encodeURIComponent(authority)}`,
      },
      metadata: { authority, sandbox: String(this.sandbox) },
    };
  }

  async verify(input: GatewayVerifyInput): Promise<GatewayVerifyResult> {
    assertPaymentAmount(input.amount);
    assertZarinPalEnvironment(input.metadata);
    const authority = input.metadata.authority || input.providerReference;
    if (
      !authority ||
      (input.callback.Authority && input.callback.Authority !== authority)
    )
      throw new Error("مرجع پرداخت همخوانی ندارد.");
    const response = await gatewayFetch(`${this.apiBase}/payment/verify.json`, {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({
        merchant_id: this.merchantId,
        amount: input.amount,
        authority,
      }),
    });
    const body = await readJson(response);
    const data = (body.data ?? {}) as Record<string, unknown>;
    const code = Number(data.code ?? -1);
    const reference =
      typeof data.ref_id === "string"
        ? data.ref_id.trim()
        : Number.isSafeInteger(data.ref_id) && Number(data.ref_id) > 0
          ? String(data.ref_id)
          : "";
    return {
      verified: response.ok && [100, 101].includes(code) && !!reference,
      providerReference: reference,
      message: String(
        body.errors ? JSON.stringify(body.errors) : `کد پاسخ زرین‌پال: ${code}`,
      ),
    };
  }
}

export class SamanGateway {
  readonly name = "saman" as const;
  private readonly terminalId: string;

  constructor() {
    this.terminalId = Deno.env.get("SAMAN_TERMINAL_ID") ?? "";
    if (Deno.env.get("SAMAN_CONTRACT_CONFIRMED") !== "true")
      throw new Error("درگاه سامان هنوز برای پرداخت واقعی فعال نشده است.");
    if (!this.terminalId)
      throw new Error("شماره ترمینال سامان تنظیم نشده است.");
  }

  async create(input: GatewayCreateInput): Promise<GatewayCreateResult> {
    assertPaymentAmount(input.amount);
    const transactionKey = `${input.orderId}-${crypto.randomUUID()}`;
    const response = await gatewayFetch(
      "https://sep.shaparak.ir/onlinepg/onlinepg",
      {
        method: "POST",
        headers: jsonHeaders,
        body: JSON.stringify({
          Action: "token",
          TerminalId: this.terminalId,
          RedirectUrl: input.callbackUrl,
          TxnRandomSessionKey: transactionKey,
          ResNum: input.orderId,
          Amount: input.amount,
        }),
      },
    );
    const body = await readJson(response);
    const token = String(body.token ?? body.Token ?? "");
    if (!response.ok || !token)
      throw new Error(`سامان توکن پرداخت صادر نکرد (${response.status}).`);
    return {
      providerReference: token,
      redirect: {
        method: "POST",
        action: "https://sep.shaparak.ir/OnlinePG/SendToken",
        fields: { token, RedirectURL: input.callbackUrl },
      },
      metadata: {
        token,
        transactionKey,
        terminalId: this.terminalId,
        orderId: input.orderId,
      },
    };
  }

  async verify(input: GatewayVerifyInput): Promise<GatewayVerifyResult> {
    assertPaymentAmount(input.amount);
    // SEP must be enabled only after testing the acquirer's response contract.
    if (Deno.env.get("SAMAN_CONTRACT_CONFIRMED") !== "true")
      throw new Error("تأیید قرارداد پاسخ سامان توسط پذیرنده لازم است.");
    const refNum = input.metadata.refNum || input.callback.RefNum;
    if (!refNum || !input.metadata.transactionKey)
      throw new Error("مرجع تأیید سامان دریافت نشده است.");
    if (
      input.metadata.terminalId !== this.terminalId ||
      (input.metadata.refNum &&
        input.callback.RefNum &&
        input.metadata.refNum !== input.callback.RefNum)
    ) {
      throw new Error("مرجع یا ترمینال سامان همخوانی ندارد.");
    }
    const transactionKey = input.metadata.transactionKey;
    const response = await gatewayFetch(
      "https://sep.shaparak.ir/verifyTxnRandomSessionkey/ipg/VerifyTransaction",
      {
        method: "POST",
        headers: jsonHeaders,
        body: JSON.stringify({
          RefNum: refNum,
          TerminalId: this.terminalId,
          TxnRandomSessionKey: transactionKey,
          IgnoreNationalcode: true,
        }),
      },
    );
    const body = await readJson(response);
    const detail = (body.TransactionDetail ?? {}) as Record<string, unknown>;
    const amount = Number(
      detail.OrginalAmount ?? detail.OriginalAmount ?? detail.Amount,
    );
    const matches =
      String(detail.RefNum ?? "") === refNum &&
      String(detail.TerminalNumber ?? detail.TerminalId ?? "") ===
        this.terminalId;
    return {
      verified:
        response.ok &&
        body.Success === true &&
        body.ResultCode === 0 &&
        Number.isSafeInteger(amount) &&
        amount === input.amount &&
        matches,
      providerReference: refNum,
      message: "نتیجه تأیید سامان باید با مبلغ و مرجع سفارش یکسان باشد.",
    };
  }
}

export function gateway(name: GatewayName) {
  return name === "zarinpal" ? new ZarinPalGateway() : new SamanGateway();
}
