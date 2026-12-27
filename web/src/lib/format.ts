const BR = "pt-BR";
const TZ = "America/Sao_Paulo";

export const dash = "—";

export function num(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return dash;
  return value.toLocaleString(BR, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function pct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return dash;
  return `${(value * 100).toLocaleString(BR, { minimumFractionDigits: digits, maximumFractionDigits: digits })}%`;
}

/** Diferença em pontos percentuais, com sinal: +13,9 p.p. */
export function pp(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return dash;
  const sign = value > 0 ? "+" : "";
  return `${sign}${(value * 100).toLocaleString(BR, { minimumFractionDigits: digits, maximumFractionDigits: digits })} p.p.`;
}

export function signedPct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return dash;
  return `${value > 0 ? "+" : ""}${pct(value, digits)}`;
}

export function signed(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return dash;
  return `${value > 0 ? "+" : ""}${num(value, digits)}`;
}

/** Número digitado com vírgula ou ponto; null se inválido. O limite de casas impede ler "1.000" (mil) como 1. */
export function parseDecimal(text: string, maxDigits: number): number | null {
  const value = text.trim().replace(/[.,]$/, ""); // "28," no meio da digitação já vale 28
  return new RegExp(`^\\d+([.,]\\d{1,${maxDigits}})?$`).test(value) ? Number(value.replace(",", ".")) : null;
}

export function money(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return dash;
  return value.toLocaleString(BR, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function tipoff(value: string | null | undefined): string {
  if (!value) return "Horário a confirmar";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Horário a confirmar";
  return date.toLocaleString(BR, { timeZone: TZ, weekday: "short", hour: "2-digit", minute: "2-digit" }) + " (Brasília)";
}

export function dateTime(value: string | null | undefined): string {
  if (!value) return dash;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return dash;
  return date.toLocaleString(BR, { timeZone: TZ, day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

export function shortDate(value: string): string {
  const [y, m, d] = value.split("-");
  return y && m && d ? `${d}/${m}` : value;
}

export function ageLabel(value: string | null | undefined): string {
  if (!value) return "sem horário";
  const minutes = (Date.now() - new Date(value).getTime()) / 60000;
  if (!Number.isFinite(minutes)) return "sem horário";
  if (minutes < 60) return `há ${Math.max(1, Math.round(minutes))} min`;
  if (minutes < 60 * 48) return `há ${Math.round(minutes / 60)} h`;
  return `há ${Math.round(minutes / 1440)} dias`;
}
