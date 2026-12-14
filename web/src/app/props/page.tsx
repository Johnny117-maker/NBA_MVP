"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { Disclaimer, ErrorState, LoadingGrid, matchesName, PageHeader, PlayerSearch, Section } from "@/components/common";
import { OpportunityCard } from "@/components/opportunity-card";
import { PlayerDetailPanel } from "@/components/player-detail";
import { type Board, useApi } from "@/lib/api";
import { num, pct } from "@/lib/format";
import { cn } from "@/lib/utils";

const MARKETS: [string, string][] = [
  ["pts", "Pontos"], ["reb", "Rebotes"], ["ast", "Assistências"], ["pr", "PTS+REB"], ["pa", "PTS+AST"],
  ["ra", "REB+AST"], ["pra", "PTS+REB+AST"], ["stl", "Roubos"], ["blk", "Tocos"], ["tov", "Turnovers"], ["fg3m", "Cestas de 3"],
];

interface Leader {
  player_id: number;
  player_name: string;
  team: string;
  games: number;
  season_mean: number;
  last5: number;
  last10: number;
  std: number;
  consistency: number | null;
  minutes: number;
}

function Props() {
  const params = useSearchParams();
  const router = useRouter();
  const [market, setMarket] = useState("pts");
  const [query, setQuery] = useState("");
  const searching = query.trim() !== "";
  const selected = params.get("player");
  const leaders = useApi<Leader[]>(`/api/players/leaders?market=${market}&min_games=5&limit=40`);
  const board = useApi<Board>("/api/board");
  const todays = [...(board.data?.cards ?? []), ...(board.data?.readings ?? [])].filter(
    // Com busca ativa, mostra o jogador em todos os mercados.
    (c) => c.bet_type === "player" && (searching ? matchesName(c.selection, query) : c.market === market),
  );
  const leaderRows = (leaders.data ?? []).filter((r) => matchesName(r.player_name, query));

  return (
    <>
      <PageHeader eyebrow="Player Props" title="Mercados de jogadores" description="Média, forma recente e consistência por mercado. Clique num jogador para ver a projeção contra uma linha." />
      <PlayerSearch value={query} onChange={setQuery} />
      <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Mercado">
        {MARKETS.map(([key, label]) => (
          <button key={key} role="radio" aria-checked={market === key} onClick={() => setMarket(key)}
            className={cn("rounded-full border px-3 py-1 text-xs", market === key ? "border-primary bg-primary/15 text-primary" : "border-border text-muted-foreground hover:text-foreground")}>
            {label}
          </button>
        ))}
      </div>
      {selected && <PlayerDetailPanel key={`${selected}-${market}`} playerId={Number(selected)} initialMarket={market} />}
      {todays.length > 0 && (
        <Section title={searching ? `Hoje para “${query.trim()}”` : "Hoje neste mercado"} hint={board.data?.data_status.odds_available ? "Com odds reais" : "Leituras sem odd"}>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {todays.map((card) => <OpportunityCard key={card.id} card={card} compact />)}
          </div>
        </Section>
      )}
      {searching && board.data && todays.length === 0 && (
        <p className="rounded-xl border border-border bg-card px-4 py-3 text-sm text-muted-foreground">
          Nenhuma recomendação hoje para “{query.trim()}”. O jogador pode não ter jogo ou linha hoje.
        </p>
      )}
      <Section title="Líderes da temporada" hint="Mínimo de 5 jogos">
        {leaders.error && <ErrorState error={leaders.error} onRetry={leaders.reload} />}
        {leaders.loading && !leaders.data && <LoadingGrid rows={1} />}
        {leaders.data && (
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <table className="tabular w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-muted-foreground">
                  {["Jogador", "Time", "J", "Média", "Últ. 5", "Últ. 10", "Desvio", "Consist.", "Min"].map((h, i) => (
                    <th key={h} className={cn("px-3 py-2 font-medium", i < 2 ? "text-left" : "text-right")}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {leaderRows.map((r) => (
                  <tr key={r.player_id} onClick={() => router.replace(`/props?player=${r.player_id}`)}
                    className={cn("cursor-pointer border-b border-border/60 last:border-0 hover:bg-accent/40", String(r.player_id) === selected && "bg-accent/60")}>
                    <td className="px-3 py-2 font-medium">{r.player_name}</td>
                    <td className="px-3 py-2 text-muted-foreground">{r.team}</td>
                    <td className="px-3 py-2 text-right">{r.games}</td>
                    <td className="px-3 py-2 text-right font-semibold">{num(r.season_mean)}</td>
                    <td className={cn("px-3 py-2 text-right", r.last5 > r.season_mean ? "text-positive" : "text-muted-foreground")}>{num(r.last5)}</td>
                    <td className="px-3 py-2 text-right">{num(r.last10)}</td>
                    <td className="px-3 py-2 text-right">{num(r.std)}</td>
                    <td className="px-3 py-2 text-right">{pct(r.consistency, 0)}</td>
                    <td className="px-3 py-2 text-right">{num(r.minutes, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      <Disclaimer />
    </>
  );
}

export default function PropsPage() {
  return <Suspense fallback={<LoadingGrid rows={3} />}><Props /></Suspense>;
}
