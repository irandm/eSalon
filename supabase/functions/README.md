# درگاه‌های پرداخت ای‌سالن

این Edge Functionها کلیدهای درگاه را سمت سرور نگه می‌دارند:

- `payment-create`: تراکنش pending را از Supabase می‌خواند، مبلغ را از دیتابیس می‌گیرد، از زرین‌پال یا سامان توکن می‌گیرد و redirect را برمی‌گرداند.
- `payment-callback`: callback درگاه را دریافت می‌کند، تراکنش را با API رسمی/ارائه‌شده‌ی درگاه verify می‌کند و فقط در صورت تطبیق مبلغ، `verify_payment_webhook` را اجرا می‌کند.

## Secrets

در Supabase این مقادیر را تنظیم کنید:

```sh
supabase secrets set PUBLIC_APP_URL=https://your-domain.example
supabase secrets set ZARINPAL_MERCHANT_ID=your-merchant-id
supabase secrets set ZARINPAL_SANDBOX=true
supabase secrets set SAMAN_TERMINAL_ID=your-terminal-id
```

کلید سرویس Supabase به‌صورت خودکار در Edge Function در دسترس است. آن را در متغیر `NEXT_PUBLIC_*` قرار ندهید.

## Deploy

```sh
supabase functions deploy payment-create
supabase functions deploy payment-callback
```

درگاه زرین‌پال از API v4 با `request.json` و `verify.json` استفاده می‌کند و سامان SEP از دریافت توکن `onlinepg/onlinepg`، انتقال به `OnlinePG/SendToken` و تأیید `verifyTxnRandomSessionkey/ipg/VerifyTransaction` استفاده می‌کند. URLها در [مستندات API زرین‌پال](https://zarinpal-lab.github.io/API-Docs/) و [راهنمای API SEP](https://gate.sepglobal.io/api/) قابل بررسی هستند؛ قبل از production مقدارهای sandbox و قرارداد پذیرندگی خود را تست کنید.
