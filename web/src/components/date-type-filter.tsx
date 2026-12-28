import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** Datas vazias = sem limite; nenhum tipo marcado = todos. */
export interface Filter { start: string; end: string; types: string[] }
export const NO_FILTER: Filter = { start: "", end: "", types: [] };

const dateInput = "rounded-lg border border-input bg-card px-2.5 py-1 text-sm dark:scheme-dark";

/** Segmentadores de data do jogo e tipo de aposta. `options`: chave, nome e explicação opcional. */
export function DateTypeFilter({ value, onChange, options, children }: { value: Filter; onChange: (next: Filter) => void; options: readonly (readonly [string, string, string?])[]; children?: ReactNode }) {
  const { start, end, types } = value;
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl border border-border bg-card px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Data do jogo">
        <span className="text-muted-foreground">Data</span>
        <input type="date" aria-label="De" value={start} max={end || undefined} onChange={(e) => onChange({ ...value, start: e.target.value })} className={dateInput} />
        <span className="text-muted-foreground">até</span>
        <input type="date" aria-label="Até" value={end} min={start || undefined} onChange={(e) => onChange({ ...value, end: e.target.value })} className={dateInput} />
      </div>
      <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Tipo de aposta">
        <span className="mr-1 text-muted-foreground">Tipo de aposta</span>
        {options.map(([key, label, title]) => {
          const on = types.includes(key);
          return (
            <button key={key} type="button" aria-pressed={on} title={title}
              onClick={() => onChange({ ...value, types: on ? types.filter((k) => k !== key) : [...types, key] })}
              className={cn("rounded-full border px-3 py-1 text-xs", on ? "border-primary bg-primary/15 text-primary" : "border-border text-muted-foreground hover:text-foreground")}>
              {label}
            </button>
          );
        })}
      </div>
      {(start || end || types.length > 0) && <button type="button" onClick={() => onChange(NO_FILTER)} className="text-xs text-muted-foreground underline underline-offset-4 hover:text-foreground">Limpar filtros</button>}
      {children}
    </div>
  );
}
