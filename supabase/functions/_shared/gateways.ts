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

const jsonHeaders = { "Content-Type": "application/json", Accept: "application/json" };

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

export class ZarinPalGateway {
  readonly name = "zarinpal" as const;
  private readonly merchantId: string;
  private readonly sandbox: boolean;

  constructor() {
    this.merchantId = Deno.env.get("ZARINPAL_MERCHANT_ID") ?? "";
    this.sandbox = envBoolean("ZARINPAL_SANDBOX");
    if (!this.merchantId) throw new Error("کلید پذیرنده زرین‌پال تنظیم نشده است.");
  }

  private get apiBase() {
    return this.sandbox ? "https://sandbox.zarinpal.com/pg/v4" : "https://api.zarinpal.com/pg/v4";
  }

  async create(input: GatewayCreateInput): Promise<GatewayCreateResult> {
    const response = await fetch(`${this.apiBase}/payment/request.json`, {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({
        merchant_id: this.merchantId,
        amount: input.amount,
        description: input.description,
        callback_url: input.callbackUrl,
        metadata: {},
      }),
    });
    const body = await readJson(response);
    const data = (body.data ?? {}) as Record<string, unknown>;
    const code = Number(data.code ?? -1);
    const authority = String(data.authority ?? "");
    if (!response.ok || !authority || ![100, 101].includes(code)) {
      throw new Error(`زرین‌پال درخواست پرداخت را نپذیرفت (${code}).`);
    }
    return {
      providerReference: authority,
      redirect: {
        method: "GET",
        action: `${this.sandbox ? "https://sandbox.zarinpal.com" : "https://www.zarinpal.com"}/pg/StartPay/${authority}`,
      },
      metadata: { authority, sandbox: String(this.sandbox) },
    };
  }

  async verify(input: GatewayVerifyInput): Promise<GatewayVerifyResult> {
    const authority = input.providerReference || input.callback.Authority || input.metadata.authority;
    const response = await fetch(`${this.apiBase}/payment/verify.json`, {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ merchant_id: this.merchantId, amount: input.amount, authority }),
    });
    const body = await readJson(response);
    const data = (body.data ?? {}) as Record<string, unknown>;
    const code = Number(data.code ?? -1);
    return {
      verified: response.ok && [100, 101].includes(code),
      providerReference: String(data.ref_id ?? authority),
      message: String(body.errors ? JSON.stringify(body.errors) : `کد پاسخ زرین‌پال: ${code}`),
    };
  }
}

export class SamanGateway {
  readonly name = "saman" as const;
  private readonly terminalId: string;

  constructor() {
    this.terminalId = Deno.env.get("SAMAN_TERMINAL_ID") ?? "";
    if (!this.terminalId) throw new Error("شماره ترمینال سامان تنظیم نشده است.");
  }

  async create(input: GatewayCreateInput): Promise<GatewayCreateResult> {
    const transactionKey = `${input.orderId}-${crypto.randomUUID()}`;
    const response = await fetch("https://sep.shaparak.ir/onlinepg/onlinepg", {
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
    });
    const body = await readJson(response);
    const token = String(body.token ?? body.Token ?? "");
    if (!response.ok || !token) throw new Error(`سامان توکن پرداخت صادر نکرد (${response.status}).`);
    return {
      providerReference: token,
      redirect: {
        method: "POST",
        action: "https://sep.shaparak.ir/OnlinePG/SendToken",
        fields: { token, RedirectURL: input.callbackUrl },
      },
      metadata: { token, transactionKey, terminalId: this.terminalId },
    };
  }

  async verify(input: GatewayVerifyInput): Promise<GatewayVerifyResult> {
    const refNum = input.callback.RefNum || input.providerReference;
    const transactionKey = input.metadata.transactionKey || input.callback.TxnRandomSessionKey || "";
    const response = await fetch("https://sep.shaparak.ir/verifyTxnRandomSessionkey/ipg/VerifyTransaction", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({
        RefNum: refNum,
        TerminalId: this.terminalId,
        TxnRandomSessionKey: transactionKey,
        IgnoreNationalcode: true,
      }),
    });
    const bodyText = await response.text();
    let numeric = Number(bodyText.trim());
    if (!Number.isFinite(numeric) && bodyText.trim().startsWith("{")) {
      const parsed = JSON.parse(bodyText) as Record<string, unknown>;
      numeric = Number(parsed.ResultCode ?? parsed.resultCode ?? parsed.Result ?? parsed.result ?? 0);
    }
    return {
      verified: response.ok && numeric > 0,
      providerReference: refNum,
      message: `پاسخ تأیید سامان: ${numeric}`,
    };
  }
}

export function gateway(name: GatewayName) {
  return name === "zarinpal" ? new ZarinPalGateway() : new SamanGateway();
}
