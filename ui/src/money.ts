export function money(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return "unread";
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const dollars = Math.trunc(abs / 100).toLocaleString("en-US");
  return `${sign}$${dollars}.${String(abs % 100).padStart(2, "0")}`;
}

/** Dollars as typed ("1,130.16") to integer cents, without floating point. */
export function toCents(text: string): number | null {
  const match = /^\s*(-)?\$?\s*([\d,]+)(?:\.(\d{1,2}))?\s*$/.exec(text);
  if (!match) return null;
  const whole = Number(match[2]!.replaceAll(",", ""));
  const fraction = Number((match[3] ?? "0").padEnd(2, "0"));
  return (match[1] ? -1 : 1) * (whole * 100 + fraction);
}
