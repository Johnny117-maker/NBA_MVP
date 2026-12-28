import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** Datas vazias = sem limite; nenhuma opção marcada = todas. */
export interface Filter { start: string; end: string; types: string[]; groups: string[]; sides: string[] }
export const NO_FILTER: Filter = { start: "", end: "", types: [], groups: [], sides: [] };

/** Chave, nome e explicação opcional. */
export type Options = readonly (readonly [string, string, string?])[];

/** A regra é do servidor: `pick_group` em src/betting/tracker.py. */
export const GROUPS = [
  ["Esperado", "Esperado", "chance de 60% ou mais, com odd até 2,00"],
  ["Vantagem", "Vantagem", "menos de 60%, mas acima do acerto que empata"],
  ["Sem vantagem", "Sem vantagem", "o preço já cobra a chance toda"],
  ["Alto risco", "Alto risco", "odd acima de 2,00: o mercado espera que perca"],
] as const;
export const SIDES = [["Over", "Over"], ["Under", "Under"]] as const;

export const dateInput = "rounded-lg border border-input bg-card px-2.5 py-1 text-sm dark:scheme-dark";

export function Chips({ label, options, value, onChange }: { label: string; options: Options; value: string[]; onChange: (next: string[]) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-1" role="group" aria-label={label}>
      <span className="mr-1 text-muted-foreground">{label}</span>
      {options.map(([key, name, title]) => {
        const on = value.includes(key);
        return (
          <button key={key} type="button" aria-pressed={on} title={title}
            onClick={() => onChange(on ? value.filter((k) => k !== key) : [...value, key])}
            className={cn("rounded-full border px-3 py-1 text-xs", on ? "border-primary bg-primary/15 text-primary" : "border-border text-muted-foreground hover:text-foreground")}>
            {name}
          </button>
        );
      })}
    </div>
  );
}

/** Segmentadores de data do jogo, tipo de aposta, grupo e palpite (Over ou Under). */
export function PickFilter({ value, onChange, types, groups, sides, children }: { value: Filter; onChange: (next: Filter) => void; types: Options; groups: Options; sides: Options; children?: ReactNode }) {
  const { start, end } = value;
  const active = Boolean(start || end || value.types.length || value.groups.length || value.sides.length);
  const legend = groups.flatMap(([, name, title]) => (title ? [`${name}: ${title}`] : [])).join(" · ");
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl border border-border bg-card px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Data do jogo">
        <span className="text-muted-foreground">Data</span>
        <input type="date" aria-label="De" value={start} max={end || undefined} onChange={(e) => onChange({ ...value, start: e.target.value })} className={dateInput} />
        <span className="text-muted-foreground">até</span>
        <input type="date" aria-label="Até" value={end} min={start || undefined} onChange={(e) => onChange({ ...value, end: e.target.value })} className={dateInput} />
      </div>
      <Chips label="Tipo de aposta" options={types} value={value.types} onChange={(next) => onChange({ ...value, types: next })} />
      <Chips label="Grupo" options={groups} value={value.groups} onChange={(next) => onChange({ ...value, groups: next })} />
      <Chips label="Palpite" options={sides} value={value.sides} onChange={(next) => onChange({ ...value, sides: next })} />
      {active && <button type="button" onClick={() => onChange(NO_FILTER)} className="text-xs text-muted-foreground underline underline-offset-4 hover:text-foreground">Limpar filtros</button>}
      {children}
      {legend && <p className="basis-full text-xs text-muted-foreground">{legend}.</p>}
    </div>
  );
}
