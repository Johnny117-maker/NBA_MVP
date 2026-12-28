"use client";

import { ExternalLink } from "lucide-react";
import { type ReactNode, useState } from "react";

import { Disclaimer, EmptyState, ErrorState, LoadingGrid, PageHeader, Section, StatTile } from "@/components/common";
import { GROUPS, NO_FILTER, PickFilter, SIDES } from "@/components/pick-filter";
import { useApi } from "@/lib/api";
import { dash, money, num, pct, shortDate, signed, signedPct } from "@/lib/format";
import { cn } from "@/lib/utils";

export interface Summary { days: number; since: string | null; settled: number; wins: number; win_rate: number | null; profit: number; roi: number | null }
export interface Day { date: string; settled: number; wins: number; staked: number; profit: number }
export interface ExternalPick {
  date: string; selection: string; matchup: string | null; market: string; side: string; line: number | null; odds: number | null;
  group: string; probability: number | null; status: string; value: number | null; profit: number | null;
}
export interface Row { label: string; settled: number; wins: number; win_rate: number | null; profit: number | null; roi: number | null; price: number | null; roi_after_fee: number | null }
interface Game {
  date: string; matchup: string; score: string; winner: string; chance: number; winner_status: string | null;
  spread_team: string; spread_line: number | null; spread_status: string | null;
  total_side: string; total_line: number | null; total_status: string | null;
}
interface SourceReport {
  name: string; url: string; error: string | null; exchange_fee: number | null; season: Summary; daily: Day[];
  tables: { title: string; hint?: string; rows: Row[] }[]; picks: ExternalPick[]; games: Game[];
}

export const tone = (value: number) => (value >= 0 ? "text-positive" : "text-negative");
export const card = "overflow-x-auto rounded-xl border border-border bg-card";
const PAGE = 200; // linhas por vez: o LazyEdge tem milhares
const cell = "px-3 py-2 text-right";
const row = "border-b border-border/60 last:border-0";

export function Heads({ labels }: { labels: string[] }) {
  return (
    <thead><tr className="border-b border-border text-xs text-muted-foreground">
      {labels.map((label, i) => <th key={label} scope="col" className={cn("px-3 py-2 font-medium", i ? "text-right" : "text-left")}>{label}</th>)}
    </tr></thead>
  );
}

export function Status({ value }: { value: string | null }) {
  return <span className={cn("capitalize", value === "ganha" ? "text-positive" : value === "perdida" ? "text-negative" : "text-muted-foreground")}>{value ?? dash}</span>;
}

export function Breakdown({ rows }: { rows: Row[] }) {
  const priced = rows.some((r) => r.price != null);
  const paid = rows.some((r) => r.profit != null);
  return (
    <div className={card}>
      <table className="tabular w-full text-sm">
        <Heads labels={["Tipo", "Palpites", "Acertos", "Acerto", ...(priced ? ["Empata com"] : []), ...(paid ? ["Lucro (unid.)", "Retorno"] : []), ...(priced ? ["Com a taxa"] : [])]} />
        <tbody>
          {rows.map((r) => (
            <tr key={r.label} className={row}>
              <th scope="row" className="px-3 py-2 text-left font-medium whitespace-nowrap">{r.label}</th>
              <td className={cell}>{num(r.settled, 0)}</td>
              <td className={cell}>{num(r.wins, 0)}</td>
              <td className={cell}>{pct(r.win_rate)}</td>
              {priced && <td className={cn(cell, "text-muted-foreground")}>{pct(r.price)}</td>}
              {paid && <td className={cn(cell, r.profit != null && tone(r.profit))}>{money(r.profit)}</td>}
              {paid && <td className={cn(cell, r.roi != null && tone(r.roi))}>{signedPct(r.roi)}</td>}
              {priced && <td className={cn(cell, r.roi_after_fee != null && tone(r.roi_after_fee))}>{signedPct(r.roi_after_fee)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PickRows({ picks, chance }: { picks: ExternalPick[]; chance: boolean }) {
  return (
    <div className={cn(card, "max-h-160 overflow-y-auto", !picks.length && "hidden")}>
      <table className="tabular w-full text-sm">
        <Heads labels={["Palpite", "Data", "Grupo", ...(chance ? ["Chance"] : []), "Odd", "Fez", "Status", "Lucro"]} />
        <tbody>
          {picks.map((p) => (
            <tr key={`${p.date}|${p.selection}|${p.market}|${p.side}|${p.line}`} className={row}>
              <td className="px-3 py-2">
                <span className="font-medium">{p.selection}</span>{" "}
                <span className="text-xs text-muted-foreground">{p.market} {p.side} {num(p.line)}{p.matchup && ` · ${p.matchup}`}</span>
              </td>
              <td className={cn(cell, "text-muted-foreground")}>{shortDate(p.date)}</td>
              <td className={cn(cell, "text-muted-foreground")}>{p.group}</td>
              {chance && <td className={cell}>{pct(p.probability, 0)}</td>}
              <td className={cell}>{num(p.odds, 2)}</td>
              <td className={cell}>{num(p.value, 0)}</td>
              <td className={cell}><Status value={p.status} /></td>
              <td className={cn(cell, p.profit != null && tone(p.profit))}>{money(p.profit)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** `fee`: taxa sobre preço × chance de perder dos mercados de previsão; `null` = odd de casa de aposta. */
function PickTable({ picks, fee }: { picks: ExternalPick[]; fee: number | null }) {
  const [filter, setFilter] = useState(NO_FILTER);
  const [limit, setLimit] = useState(PAGE);
  const { start, end, types, groups, sides } = filter;
  const names = (key: "market" | "group") => [...new Set(picks.map((p) => p[key]))].sort().map((name) => [name, name] as const);
  const known = GROUPS.filter(([name]) => picks.some((p) => p.group === name)); // o PropLab tem selos próprios
  const rows = picks.filter((p) =>
    (!start || p.date >= start) && (!end || p.date <= end) && (!types.length || types.includes(p.market)) &&
    (!groups.length || groups.includes(p.group)) && (!sides.length || sides.includes(p.side)));
  const closed = rows.filter((p) => p.status === "ganha" || p.status === "perdida");
  const wins = closed.filter((p) => p.status === "ganha").length;
  const paid = closed.filter((p) => p.odds != null && p.profit != null);
  const profit = paid.reduce((sum, p) => sum + (p.profit ?? 0), 0);
  const roi = paid.length ? profit / paid.length : null;
  const even = paid.length ? paid.reduce((sum, p) => sum + 1 / (p.odds ?? 1), 0) / paid.length : null;
  const net = fee != null && roi != null && even != null ? roi - fee * (1 - even) : null;
  const chance = picks.some((p) => p.probability != null);
  return (
    <>
      <PickFilter value={filter} onChange={setFilter} types={names("market")} groups={known.length ? known : names("group")} sides={SIDES} />
      <div className={cn("grid grid-cols-2 gap-3", fee != null ? "lg:grid-cols-5" : "lg:grid-cols-4")}>
        <StatTile label="Palpites guardados" value={num(rows.length, 0)} detail={`${num(closed.length, 0)} fechados`} />
        <StatTile label="Acerto" value={pct(closed.length ? wins / closed.length : null)} detail={even != null ? `empata com ${pct(even)}` : undefined} />
        <StatTile label="Lucro (unidades)" value={money(paid.length ? profit : null)} detail="1 unidade por palpite" tone={paid.length ? (profit >= 0 ? "positive" : "negative") : undefined} />
        <StatTile label="Retorno" value={signedPct(roi)} detail="lucro ÷ total apostado" tone={roi != null ? (roi >= 0 ? "positive" : "negative") : undefined} />
        {fee != null && <StatTile label="Retorno com a taxa" value={signedPct(net)} detail="estimativa" tone={net != null ? (net >= 0 ? "positive" : "negative") : undefined} />}
      </div>
      {!rows.length && <EmptyState title="Nenhum palpite com esses filtros">Tire ou troque algum filtro.</EmptyState>}
      <PickRows picks={rows.slice(0, limit)} chance={chance} />
      {rows.length > limit && (
        <button type="button" onClick={() => setLimit(limit + PAGE)} className="rounded-lg border border-border bg-card px-3 py-2 text-sm hover:bg-accent">
          Mostrar mais ({num(limit, 0)} de {num(rows.length, 0)})
        </button>
      )}
    </>
  );
}

/** Tela de uma ferramenta externa. `picksNote` diz o que ela publica palpite por palpite. */
export function ExternalSourcePage({ source, title, description, picksNote, children }: { source: "lazyedge" | "proplab"; title: string; description: string; picksNote: string; children?: ReactNode }) {
  const { data, error, reload } = useApi<SourceReport>(`/api/external-picks/${source}`);
  const season = data?.season;
  const total = data?.tables[0]?.rows[0];
  const daily = data?.daily ?? [];
  // `daily` vem do mais novo ao mais antigo; o acumulado soma do começo até o dia.
  const totals = daily.map((_, i) => daily.slice(i).reduce((sum, d) => sum + d.profit, 0));

  return (
    <>
      <PageHeader
        eyebrow="Comparativo"
        title={title}
        description={description}
        actions={data && (
          <a href={data.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-sm text-primary underline-offset-4 hover:underline">
            Registro no site <ExternalLink className="size-3" aria-hidden />
          </a>
        )}
      />
      {error && <ErrorState error={error} onRetry={reload} />}
      {!data && !error && <LoadingGrid rows={3} />}
      {data?.error && (
        <p role="alert" className="rounded-xl border border-grade-moderate/40 bg-grade-moderate/10 px-4 py-3 text-sm">
          {data.name}: {data.error}. Os números desta tela podem estar incompletos.
        </p>
      )}

      {data && season && (
        <>
          <Section title="Temporada" hint={season.since ? `${season.days} dias com resultado, desde ${shortDate(season.since)}` : undefined}>
            <div className={cn("grid grid-cols-2 gap-3", total?.price != null ? "lg:grid-cols-5" : "lg:grid-cols-4")}>
              <StatTile label="Palpites fechados" value={num(season.settled, 0)} detail={`${num(season.wins, 0)} acertos`} />
              <StatTile label="Acerto" value={pct(season.win_rate)} detail={total?.price != null ? `empata com ${pct(total.price)}` : undefined} />
              <StatTile label="Lucro (unidades)" value={money(season.profit)} detail="1 unidade por palpite" tone={season.profit >= 0 ? "positive" : "negative"} />
              <StatTile label="Retorno" value={signedPct(season.roi)} detail="lucro ÷ total apostado" tone={(season.roi ?? 0) >= 0 ? "positive" : "negative"} />
              {total?.price != null && <StatTile label="Retorno com a taxa" value={signedPct(total.roi_after_fee)} detail="estimativa" tone={(total.roi_after_fee ?? 0) >= 0 ? "positive" : "negative"} />}
            </div>
            {children}
          </Section>

          {data.tables.map((t) => <Section key={t.title} title={t.title} hint={t.hint}><Breakdown rows={t.rows} /></Section>)}

          <Section title="Palpite por palpite">
            <p className="text-xs text-muted-foreground">{picksNote}</p>
            {data.picks.length > 0 ? <PickTable picks={data.picks} fee={data.exchange_fee} /> : <EmptyState title="Nenhum palpite guardado ainda" />}
          </Section>

          {data.games.length > 0 && (
            <Section title="Palpites de jogo, um a um" hint={`${data.games.length} jogos`}>
              <div className={cn(card, "max-h-160 overflow-y-auto")}>
                <table className="tabular w-full text-sm">
                  <Heads labels={["Jogo", "Data", "Placar", "Vencedor", "Spread", "Total"]} />
                  <tbody>
                    {data.games.map((g) => (
                      <tr key={`${g.date}|${g.matchup}`} className={row}>
                        <th scope="row" className="px-3 py-2 text-left font-medium whitespace-nowrap">{g.matchup}</th>
                        <td className={cn(cell, "text-muted-foreground")}>{shortDate(g.date)}</td>
                        <td className={cn(cell, "whitespace-nowrap")}>{g.score}</td>
                        <td className={cn(cell, "whitespace-nowrap")}>{g.winner} {pct(g.chance, 0)} · <Status value={g.winner_status} /></td>
                        <td className={cn(cell, "whitespace-nowrap")}>{g.spread_team} {signed(g.spread_line)} · <Status value={g.spread_status} /></td>
                        <td className={cn(cell, "whitespace-nowrap")}>{g.total_side} {num(g.total_line)} · <Status value={g.total_status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Section>
          )}

          {daily.length > 0 && (
            <Section title="Dia a dia" hint="lucro em unidades">
              <div className={cn(card, "max-h-128 overflow-y-auto")}>
                <table className="tabular w-full text-sm">
                  <Heads labels={["Data", "Palpites", "Acertos", "Acerto", "Lucro", "Acumulado"]} />
                  <tbody>
                    {daily.map((d, i) => (
                      <tr key={d.date} className={row}>
                        <th scope="row" className="px-3 py-2 text-left font-normal text-muted-foreground">{shortDate(d.date)}</th>
                        <td className={cell}>{num(d.settled, 0)}</td>
                        <td className={cell}>{num(d.wins, 0)}</td>
                        <td className={cell}>{pct(d.settled ? d.wins / d.settled : null)}</td>
                        <td className={cn(cell, tone(d.profit))}>{money(d.profit)}</td>
                        <td className={cn(cell, tone(totals[i]))}>{money(totals[i])}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Section>
          )}
        </>
      )}
      <Disclaimer />
    </>
  );
}
