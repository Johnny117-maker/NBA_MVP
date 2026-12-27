"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { type ReactNode, Suspense, useState } from "react";

import { Sparkline } from "@/components/charts";
import { DataStatusBar, Disclaimer, EmptyState, ErrorState, LoadingGrid, matchesName, PageHeader, PlayerSearch, Section } from "@/components/common";
import { OddsCalculator } from "@/components/odds-calculator";
import { PlayerDetailPanel } from "@/components/player-detail";
import { type DataStatus, useApi } from "@/lib/api";
import { num, pct, signedPct } from "@/lib/format";
import { cn } from "@/lib/utils";

type Side = "Over" | "Under";

interface PanelRow {
  player_id: number;
  player_name: string;
  team: string;
  matchup: string;
  opponent: string;
  injury_status: string | null;
  market: string;
  market_label: string;
  line: number;
  sides: Partial<Record<Side, { odds: number; bookmaker: string; hit_probability: number | null }>>;
  /** Últimos 10 jogos da temporada, do mais antigo ao mais recente. */
  values: number[];
  mean: number | null;
  over: number;
  under: number;
  /** O que o adversário cede no mercado; rank 1 = cede mais. */
  defense: { allowed: number; rank: number; vs_league: number } | null;
}

interface Panel {
  rows: PanelRow[];
  highlights: Record<Side, PanelRow[]>;
  data_status: DataStatus;
}

const TABS = [
  ["props", "Props do dia"],
  ["resumo", "Resumo"],
  ["calculadora", "Calculadora"],
] as const;

const overRate = (r: PanelRow) => (r.over + r.under ? r.over / (r.over + r.under) : null);

const COLUMNS: { key: string; label: string; title?: string; value: (r: PanelRow) => string | number | null | undefined }[] = [
  { key: "name", label: "Jogador", value: (r) => r.player_name },
  { key: "line", label: "Linha", value: (r) => r.line },
  { key: "over", label: "Over", title: "Melhor odd do Over nesta linha", value: (r) => r.sides.Over?.odds },
  { key: "under", label: "Under", title: "Melhor odd do Under nesta linha", value: (r) => r.sides.Under?.odds },
  { key: "mean", label: "Média 10", value: (r) => r.mean },
  { key: "rate", label: "Bateu o Over", title: "Quantos dos últimos 10 jogos passaram da linha", value: overRate },
  { key: "chance", label: "Chance do Over", title: "Média do modelo com o mercado, a mesma dos palpites", value: (r) => r.sides.Over?.hit_probability },
  { key: "defense", label: "Defesa", title: "Quanto o adversário cede contra a média da liga. 1º = cede mais", value: (r) => r.defense?.vs_league },
];

function PlayerLink({ row, tab }: { row: PanelRow; tab: string }) {
  return (
    <>
      <Link href={`/painel?aba=${tab}&player=${row.player_id}&market=${row.market}`} className="font-medium hover:underline">
        {row.player_name}
      </Link>
      {row.injury_status && row.injury_status !== "Disponível" && (
        <span className="block text-xs font-medium text-negative">{row.injury_status}</span>
      )}
    </>
  );
}

function PropsTable({ rows }: { rows: PanelRow[] }) {
  const [chosenMarket, setMarket] = useState("pts");
  const [query, setQuery] = useState("");
  const [team, setTeam] = useState("");
  const [minRate, setMinRate] = useState(0);
  const [sort, setSort] = useState({ key: "rate", desc: true });

  const markets = [...new Map(rows.map((r) => [r.market, r.market_label]))];
  const market = markets.some(([key]) => key === chosenMarket) ? chosenMarket : markets[0]?.[0];
  const value = COLUMNS.find((c) => c.key === sort.key)!.value;
  const shown = rows
    .filter((r) => r.market === market && matchesName(r.player_name, query) && (!team || r.team === team) && (overRate(r) ?? 0) * 100 >= minRate)
    .sort((a, b) => {
      const [x, y] = [value(a), value(b)];
      const tie = a.player_name.localeCompare(b.player_name, "pt-BR");
      if (x == null || y == null) return x == y ? tie : x == null ? 1 : -1; // sem valor vai para o fim nos dois sentidos
      const order = typeof x === "string" ? x.localeCompare(String(y), "pt-BR") : x - Number(y);
      return (sort.desc ? -order : order) || tie;
    });
  const select = "rounded-lg border border-input bg-card px-2.5 py-1.5 text-sm";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Mercado">
        {markets.map(([key, label]) => (
          <button key={key} role="radio" aria-checked={market === key} onClick={() => setMarket(key)}
            className={cn("rounded-full border px-3 py-1 text-xs", market === key ? "border-primary bg-primary/15 text-primary" : "border-border text-muted-foreground hover:text-foreground")}>
            {label}
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <PlayerSearch value={query} onChange={setQuery} />
        <select aria-label="Time" value={team} onChange={(e) => setTeam(e.target.value)} className={select}>
          <option value="">Todos os times</option>
          {[...new Set(rows.map((r) => r.team))].sort().map((t) => <option key={t}>{t}</option>)}
        </select>
        <select aria-label="Mínimo de Over nos últimos 10" value={minRate} onChange={(e) => setMinRate(Number(e.target.value))} className={select}>
          <option value={0}>Qualquer taxa</option>
          {[50, 60, 70, 80].map((n) => <option key={n} value={n}>Bateu o Over em {n}% ou mais</option>)}
        </select>
      </div>
      {shown.length === 0 ? (
        <EmptyState title="Nenhum jogador com esses filtros" />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="tabular w-full text-sm whitespace-nowrap">
            <thead>
              <tr className="border-b border-border text-xs text-muted-foreground">
                {COLUMNS.map((c, i) => (
                  <th key={c.key} title={c.title} aria-sort={sort.key === c.key ? (sort.desc ? "descending" : "ascending") : undefined}
                    className={cn("px-3 py-2 font-medium", i ? "text-right" : "sticky left-0 bg-card text-left")}>
                    <button onClick={() => setSort({ key: c.key, desc: sort.key === c.key ? !sort.desc : c.key !== "name" })} className="hover:text-foreground">
                      {c.label} <span aria-hidden>{sort.key === c.key ? (sort.desc ? "↓" : "↑") : ""}</span>
                    </button>
                  </th>
                ))}
                <th className="px-3 py-2 text-left font-medium">Últimos 10</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.player_id} className="border-b border-border/60 last:border-0 hover:bg-accent/40">
                  <td className="sticky left-0 bg-card px-3 py-2">
                    <PlayerLink row={r} tab="props" />
                    <span className="block text-xs text-muted-foreground">{r.team} · {r.matchup}</span>
                  </td>
                  <td className="px-3 py-2 text-right font-semibold">{num(r.line)}</td>
                  {(["Over", "Under"] as const).map((side) => (
                    <td key={side} className="px-3 py-2 text-right">
                      {num(r.sides[side]?.odds, 2)}
                      <span className="block text-xs text-muted-foreground">{r.sides[side]?.bookmaker}</span>
                    </td>
                  ))}
                  <td className="px-3 py-2 text-right">{num(r.mean)}</td>
                  <td className="px-3 py-2 text-right">
                    <strong className="font-semibold">{pct(overRate(r), 0)}</strong>
                    <span className="block text-xs text-muted-foreground">{r.over} de {r.over + r.under}</span>
                  </td>
                  <td className="px-3 py-2 text-right">
                    {pct(r.sides.Over?.hit_probability, 0)}
                    {r.sides.Over && <span className="block text-xs text-muted-foreground">empata com {pct(1 / r.sides.Over.odds, 0)}</span>}
                  </td>
                  <td className="px-3 py-2 text-right">
                    {signedPct(r.defense?.vs_league, 0)}
                    {r.defense && <span className="block text-xs text-muted-foreground">{r.opponent} · {r.defense.rank}º</span>}
                  </td>
                  <td className="px-3 py-2"><Sparkline values={r.values} line={r.line} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        A linha é a principal do dia, com a melhor odd de cada lado. Valor igual à linha não conta. Só aparecem mercados com cotação na
        consulta diária; para os outros, abra o jogador e digite a linha da sua casa.
      </p>
    </div>
  );
}

function Highlights({ rows, side }: { rows: PanelRow[]; side: Side }) {
  return (
    <Section title={side === "Over" ? "Mais passaram da linha" : "Mais ficaram abaixo da linha"}>
      {rows.length === 0 ? (
        <EmptyState title="Nenhuma linha aberta" />
      ) : (
        <ol className="divide-y divide-border rounded-xl border border-border bg-card">
          {rows.map((r) => {
            const quote = r.sides[side]!;
            return (
              <li key={`${r.player_id}-${r.market}`} className="flex items-center justify-between gap-4 px-4 py-3 text-sm">
                <div>
                  <PlayerLink row={r} tab="resumo" />
                  <p className="text-xs text-muted-foreground">
                    {r.market_label} · {side} {num(r.line)} · {quote.bookmaker} {num(quote.odds, 2)}
                  </p>
                </div>
                <p className="tabular text-right">
                  <strong className="font-semibold">{side === "Over" ? r.over : r.under} de {r.over + r.under}</strong>
                  <span className="block text-xs text-muted-foreground">
                    chance {pct(quote.hit_probability, 0)} · empata com {pct(1 / quote.odds, 0)}
                  </span>
                </p>
              </li>
            );
          })}
        </ol>
      )}
    </Section>
  );
}

function PainelProps() {
  const params = useSearchParams();
  const tab = TABS.find(([key]) => key === params.get("aba"))?.[0] ?? "props";
  const player = params.get("player");
  const market = params.get("market") ?? "pts";
  const { data, error, loading, reload } = useApi<Panel>("/api/props/panel");

  const withData = (content: (panel: Panel) => ReactNode) => (
    <>
      {error && <ErrorState error={error} onRetry={reload} />}
      {loading && !data && <LoadingGrid rows={3} />}
      {data && (
        <>
          <DataStatusBar status={data.data_status} />
          <p className="max-w-3xl rounded-xl border border-grade-moderate/40 bg-grade-moderate/10 px-4 py-3 text-sm">
            A taxa dos últimos 10 jogos conta o que já aconteceu. No teste de 26/12 ela não ajudou a prever o jogo seguinte, por isso não
            entra nas indicações do dia. Para decidir, compare a chance com o empate da odd.
          </p>
          {data.rows.length ? content(data) : (
            <EmptyState title="Nenhuma linha aberta agora">Os jogadores aparecem depois da consulta de odds do dia e saem quando o jogo começa.</EmptyState>
          )}
        </>
      )}
    </>
  );

  return (
    <>
      <PageHeader eyebrow="Painel Props" title="Últimos 10 jogos contra a linha" description="Histórico recente, odds do dia e defesa do adversário por jogador." />
      <nav aria-label="Abas do Painel Props" className="flex gap-1 border-b border-border">
        {TABS.map(([key, label]) => (
          <Link key={key} href={`/painel?aba=${key}`} aria-current={tab === key ? "page" : undefined}
            className={cn("-mb-px border-b-2 px-4 py-2 text-sm", tab === key ? "border-primary font-medium" : "border-transparent text-muted-foreground hover:text-foreground")}>
            {label}
          </Link>
        ))}
      </nav>
      {player && tab !== "calculadora" && (
        <div className="space-y-2">
          <Link href={`/painel?aba=${tab}`} className="text-sm text-primary hover:underline">Fechar jogador</Link>
          <PlayerDetailPanel key={`${player}-${market}`} playerId={Number(player)} initialMarket={market} />
        </div>
      )}
      {tab === "props" && withData((panel) => <PropsTable rows={panel.rows} />)}
      {tab === "resumo" && withData((panel) => (
        <div className="grid gap-8 lg:grid-cols-2">
          <Highlights rows={panel.highlights.Over} side="Over" />
          <Highlights rows={panel.highlights.Under} side="Under" />
        </div>
      ))}
      {tab === "calculadora" && <OddsCalculator />}
      <Disclaimer />
    </>
  );
}

export default function PainelPropsPage() {
  return <Suspense fallback={<LoadingGrid rows={3} />}><PainelProps /></Suspense>;
}
