export const number = (n: number) => new Intl.NumberFormat("fa-IR").format(n);
export const date = (
  s: string,
  opts: Intl.DateTimeFormatOptions = { day: "numeric", month: "long" },
) =>
  new Intl.DateTimeFormat("fa-IR", { timeZone: "Asia/Tehran", ...opts }).format(
    new Date(s),
  );
export const dateKey = (value: string | Date) =>
  new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Tehran",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(value));
