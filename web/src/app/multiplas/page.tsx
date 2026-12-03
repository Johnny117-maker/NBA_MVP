"use client";

import { AlertTriangle, Layers, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Disclaimer, EmptyState, ErrorState, PageHeader, Section, StatTile } from "@/components/common";
import { api, type ApiError, type Board, type Card, useApi } from "@/lib/api";
import { money, num, pct, signedPct } from "@/lib/format";
import { useParlay } from "@/lib/parlay-store";
import { cn } from "@/lib/utils";

interface ParlayResult {
  legs: number;
  combined_odds: number | null;
  independent_probability: number;
  joint_probability: number;
  correlation_effect: number;
  expected_value: number | null;
  average_single_ev: number | null;
  potential_return: number | null;
  stake: number;
  risk: "Baixo" | "Médio" | "Alto";
  pairs: { a: string; b: string; rho: number; common_games: number }[];
  redundancies: string[];
  notes: string[];
}

const RISK_TONE = { Baixo: "text-positive", Médio: "text-grade-moderate", Alto: "text-negative" } as const;

export default function ParlayPage() {
  const { ids, remove, clear } = useParlay();
  const board = useApi<Board>("/api/board");
  const [stakeText, setStakeText] = useState("10");
  const [maxLegs, setMaxLegs] = useState(4);
  const [outcome, setOutcome] = useState<{ key: string; result: ParlayResult | null; error: ApiError | null } | null>(null);

  const all = [...(board.data?.cards ?? []), ...(board.data?.readings ?? [])];
  const byId = new Map(all.map((c) => [c.id, c]));
  const selections = ids.map((id) => byId.get(id)).filter((c): c is Card => Boolean(c));
  const missing = board.data ? ids.filter((id) => !byId.has(id)) : [];
  const stake = Number(stakeText.replace(",", "."));
  const key = `${ids.join("|")}#${stake}#${maxLegs}`;

  const valid = Boolean(board.data) && selections.length >= 2 && stake > 0 && selections.length <= maxLegs;
  const cardIds = selections.map((c) => c.id);

  useEffect(() => {
    if (!valid) return;
    let active = true;
    api
      .post<ParlayResult>("/api/parlay", { card_ids: cardIds, stake, max_legs: maxLegs })
      .then((result) => active && setOutcome({ key, result, error: null }))
      .catch((error: ApiError) => active && setOutcome({ key, result: null, error }));
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` resume seleções, valor e limite
  }, [key, valid]);

  const current = valid && outcome?.key === key ? outcome : null;
  const result = current?.result ?? null;
  const error = current?.error ?? null;

  const label = (id: string) => byId.get(id)?.selection ?? id;

  return (
    <>
      <PageHeader
        eyebrow="Parlay Builder"
        title="Múltiplas com correlação"
        description="A probabilidade conjunta considera a correlação histórica entre as seleções do mesmo jogo, em vez de multiplicar como se fossem independentes."
        actions={ids.length > 0 && (
          <button onClick={clear} className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-sm hover:bg-accent">
            <Trash2 className="size-4" aria-hidden /> Limpar
          </button>
        )}
      />
      {board.error && <ErrorState error={board.error} onRetry={board.reload} />}
      {ids.length === 0 ? (
        <EmptyState title="Nenhuma seleção na múltipla">
          Adicione seleções pelos cards em <Link className="text-primary hover:underline" href="/betting">Betting Intelligence</Link>.
        </EmptyState>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
          <Section title={`Seleções (${selections.length}/${maxLegs})`}>
            {selections.length > maxLegs && (
              <p className="flex items-center gap-2 text-sm text-negative"><AlertTriangle className="size-4" aria-hidden /> Acima do máximo de seleções definido.</p>
            )}
            {missing.length > 0 && (
              <p className="text-xs text-muted-foreground">
                {missing.length} seleção(ões) não estão mais no quadro de hoje (jogo começou ou mudou o dia).{" "}
                <button className="text-primary hover:underline" onClick={() => missing.forEach(remove)}>Remover</button>
              </p>
            )}
            <ul className="space-y-2">
              {selections.map((c) => (
                <li key={c.id} className="flex items-center justify-between gap-3 rounded-xl border border-border bg-card px-4 py-3">
                  <div className="min-w-0">
                    <p className="truncate font-medium">{c.selection} · {c.market_label} {c.side === "win" ? "vence" : `${c.side} ${num(c.line)}`}</p>
                    <p className="text-xs text-muted-foreground">
                      {c.matchup} · prob. {pct(c.probability)} · {c.odds ? `odd ${num(c.odds, 2)} (${c.bookmaker})` : <span className="text-grade-moderate">odd indisponível</span>}
                    </p>
                  </div>
                  <button onClick={() => remove(c.id)} aria-label={`Remover ${c.selection}`} className="rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground">
                    <X className="size-4" />
                  </button>
                </li>
              ))}
            </ul>
            {selections.length === 1 && <p className="text-sm text-muted-foreground">Adicione ao menos mais uma seleção.</p>}
          </Section>

          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 rounded-xl border border-border bg-card p-4 text-sm">
              <label>
                <span className="text-xs text-muted-foreground">Orçamento (unidades)</span>
                <input value={stakeText} onChange={(e) => setStakeText(e.target.value)} inputMode="decimal" className="mt-1 w-full rounded-md border border-input bg-background px-2 py-1.5" />
              </label>
              <label>
                <span className="text-xs text-muted-foreground">Máx. de seleções</span>
                <select value={maxLegs} onChange={(e) => setMaxLegs(Number(e.target.value))} className="mt-1 w-full rounded-md border border-input bg-background px-2 py-1.5">
                  {[2, 3, 4, 5, 6, 8, 10, 12].map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
              </label>
            </div>
            {error && <ErrorState error={error} />}
            {result && (
              <>
                <div className="grid grid-cols-2 gap-3">
                  <StatTile label="Prob. conjunta" value={pct(result.joint_probability)} detail={`independente: ${pct(result.independent_probability)}`} />
                  <StatTile label="Risco" value={<span className={RISK_TONE[result.risk]}>{result.risk}</span>} detail={<span className="inline-flex items-center gap-1"><Layers className="size-3" aria-hidden />{result.legs} seleções</span>} />
                  <StatTile label="Odd combinada" value={result.combined_odds ? num(result.combined_odds, 2) : "Indisponível"} tone={result.combined_odds ? "default" : "muted"} />
                  <StatTile
                    label="EV da múltipla"
                    value={signedPct(result.expected_value)}
                    tone={result.expected_value == null ? "muted" : result.expected_value > 0 ? "positive" : "negative"}
                    detail={result.average_single_ev != null ? `média simples: ${signedPct(result.average_single_ev)}` : "sem odds"}
                  />
                </div>
                <p className="rounded-xl border border-border bg-card px-4 py-3 text-sm">
                  Retorno potencial: <strong className="tabular">{result.potential_return != null ? money(result.potential_return) : "—"}</strong> com {money(result.stake)} un.
                </p>
                {(result.redundancies.length > 0 || result.notes.length > 0) && (
                  <ul className="space-y-1 text-xs">
                    {result.redundancies.map((r) => <li key={r} className="flex gap-1.5 text-negative"><AlertTriangle className="mt-0.5 size-3 shrink-0" aria-hidden />{r}</li>)}
                    {result.notes.map((n) => <li key={n} className="text-muted-foreground">· {n}</li>)}
                  </ul>
                )}
                {result.pairs.length > 0 && (
                  <Section title="Correlações">
                    <ul className="tabular space-y-1 text-xs">
                      {result.pairs.map((p) => (
                        <li key={`${p.a}-${p.b}`} className="flex justify-between rounded-lg bg-card px-3 py-1.5">
                          <span className="truncate">{label(p.a)} × {label(p.b)}</span>
                          <span className={cn(Math.abs(p.rho) >= 0.3 ? "text-grade-moderate" : "text-muted-foreground")}>
                            ρ {num(p.rho, 2)} · {p.common_games} j
                          </span>
                        </li>
                      ))}
                    </ul>
                  </Section>
                )}
              </>
            )}
          </div>
        </div>
      )}
      <Disclaimer />
    </>
  );
}
