"use client";

import { useState } from "react";

import { HistoryVsLine } from "@/components/charts";
import { EmptyState, ErrorState, LoadingGrid, StatTile } from "@/components/common";
import { type FilterOptions, filterQuery, GameFilters, NO_FILTERS } from "@/components/game-filters";
import { PlayTypes } from "@/components/play-types";
import { ShotZones } from "@/components/shot-zones";
import { SimilarPlayers } from "@/components/similar-players";
import { type Profile, type RecentGame, useApi } from "@/lib/api";
import { num, pct } from "@/lib/format";
import { cn } from "@/lib/utils";

interface PlayerDetail {
  player_id: number;
  player_name: string;
  team: string;
  market: string;
  market_label: string;
  markets: Record<string, string>;
  profile: Profile;
  /** Jogos que passam pelos filtros (sem filtro, todos os da temporada atual). */
  games: RecentGame[];
  filter_options: FilterOptions;
  projection: {
    mean: number;
    minutes: number;
    line: number;
    line_source: string;
    over: number;
    under: number;
    raw_over: number;
    low: number;
    high: number;
    model: string;
  } | null;
  hit_rates: HitRate[];
  quotes: { side: string; line: number; odds: number; bookmaker: string; implied_probability: number; fair_probability: number | null }[];
  opponent: string | null;
}

interface HitRate {
  window: string;
  games: number;
  over: number;
  under: number;
  push: number;
  mean: number | null;
  median: number | null;
}

const WINDOW_SIZE: Record<string, number | null> = { L5: 5, L10: 10, L15: 15, L30: 30, Temporada: null };

export function PlayerDetailPanel({ playerId, initialMarket = "pts" }: { playerId: number; initialMarket?: string }) {
  const [market, setMarket] = useState(initialMarket);
  const [lineText, setLineText] = useState("");
  const [windowKey, setWindowKey] = useState("L15");
  const [filters, setFilters] = useState(NO_FILTERS);
  const [chosenDefense, setChosenDefense] = useState<string | null>(null);
  const parsedLine = Number(lineText.replace(",", "."));
  const line = lineText && Number.isFinite(parsedLine) ? parsedLine : null;
  const query = `/api/players/${playerId}?market=${market}${line !== null ? `&line=${line}` : ""}${filterQuery(filters)}`;
  const { data, error, loading, reload } = useApi<PlayerDetail>(query);

  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return loading ? <LoadingGrid rows={2} /> : null;
  const p = data.projection;
  const profile = data.profile;
  const defense = chosenDefense ?? data.opponent;
  const rateLine = p?.line ?? line;
  const size = WINDOW_SIZE[windowKey];
  const shown = size == null ? data.games : data.games.slice(-size);
  const selected = data.hit_rates.find((r) => r.window === windowKey);
  const seasonRate = data.hit_rates.find((r) => r.window === "Temporada");
  // Cotação na linha da análise. Sem margem só quando a casa cota os dois lados (fair); senão, a implícita
  // do próprio lado, com margem, sem inverter.
  const atLine = data.quotes.filter((q) => q.line === rateLine);
  const quote = atLine.find((q) => q.fair_probability != null) ?? atLine[0] ?? null;
  const fairOver = quote?.fair_probability != null ? (quote.side === "Over" ? quote.fair_probability : 1 - quote.fair_probability) : null;

  return (
    <div className="space-y-4 rounded-xl border border-border bg-card p-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs text-muted-foreground">{data.team}</p>
          <h2 className="text-xl font-semibold">{data.player_name}</h2>
          {data.opponent && <p className="text-xs text-muted-foreground">Jogo de hoje contra {data.opponent}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <input
            value={lineText}
            onChange={(e) => setLineText(e.target.value)}
            inputMode="decimal"
            placeholder="Linha da casa"
            aria-label="Linha da casa"
            className="w-32 rounded-lg border border-input bg-background px-3 py-1.5 text-sm"
          />
        </div>
      </div>

      <div className="flex flex-wrap gap-1 border-b border-border pb-2" role="radiogroup" aria-label="Mercado">
        {Object.entries(data.markets).map(([key, label]) => (
          <button
            key={key}
            role="radio"
            aria-checked={market === key}
            onClick={() => {
              setMarket(key);
              setLineText(""); // a linha digitada vale só para o mercado em que foi digitada
            }}
            className={cn(
              "rounded-lg px-3 py-1.5 text-sm transition-colors",
              market === key ? "bg-primary/15 font-medium text-foreground" : "text-muted-foreground hover:bg-accent/40",
            )}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile
          label="Projeção (não é resultado)"
          value={num(p?.mean)}
          detail={p ? `${p.model} · 80%: ${num(p.low, 0)}–${num(p.high, 0)} · ${num(p.minutes, 0)} min` : "Sem projeção"}
        />
        <StatTile
          label={p ? `Over ${num(p.line)}` : "Over"}
          value={pct(p?.over)}
          detail={p ? `Probabilidade estimada · linha: ${p.line_source}` : undefined}
        />
        <StatTile label={p ? `Under ${num(p.line)}` : "Under"} value={pct(p?.under)} detail={p ? `Sem calibração: Over ${pct(p.raw_over)}` : undefined} />
        <StatTile
          label="Odds de hoje"
          value={quote ? (fairOver != null ? `${pct(fairOver)} Over` : `${pct(quote.implied_probability)} ${quote.side}`) : "—"}
          detail={
            quote
              ? `${quote.bookmaker}: ${quote.side} ${num(quote.line)} @ ${num(quote.odds, 2)} · implícita ${fairOver != null ? "sem margem" : "com margem da casa"}`
              : "Sem cotação de casa nesta linha hoje"
          }
        />
      </div>

      <GameFilters
        value={filters}
        onChange={setFilters}
        options={data.filter_options}
        opponentToday={data.opponent}
        games={data.games.length}
        filteredMean={seasonRate?.mean ?? null}
        seasonMean={profile.season_mean}
      />

      <div className="space-y-2">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm font-semibold">Hit rate contra a linha {num(rateLine)}</h3>
          <p className="text-xs text-muted-foreground">Frequência observada nos jogos passados, não probabilidade. Clique numa janela para filtrar o gráfico.</p>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-5" role="radiogroup" aria-label="Janela de jogos">
          {data.hit_rates.map((r) => {
            const share = r.games ? r.over / r.games : null;
            return (
              <button
                key={r.window}
                role="radio"
                aria-checked={windowKey === r.window}
                onClick={() => setWindowKey(r.window)}
                className={cn(
                  "rounded-lg border px-3 py-2 text-left transition-colors",
                  windowKey === r.window ? "border-primary bg-primary/10" : "border-border hover:bg-accent/40",
                )}
              >
                <span className="flex items-baseline justify-between text-xs text-muted-foreground">
                  {r.window === "Temporada" && filters.seasons ? "Todos" : r.window} <span>{r.games} j</span>
                </span>
                <span className={cn("tabular block text-lg font-semibold", share == null ? "" : share >= 0.5 ? "text-positive" : "text-negative")}>
                  {pct(share, 0)} <span className="text-xs font-normal text-muted-foreground">Over</span>
                </span>
                <span className="tabular block text-xs text-muted-foreground">
                  {r.over} O · {r.under} U{r.push ? ` · ${r.push} P` : ""}
                </span>
              </button>
            );
          })}
        </div>
        {fairOver != null && seasonRate && seasonRate.games > 0 && (
          <p className="text-xs text-muted-foreground">
            {filterQuery(filters) ? "Jogos do recorte" : "Temporada"}: {pct(seasonRate.over / seasonRate.games, 0)} Over contra {pct(fairOver, 0)} implícito nas odds (sem margem). Frequência passada não
            ajusta adversário, minutos nem amostra.
          </p>
        )}
      </div>

      <div>
        <p className="mb-1 text-xs text-muted-foreground">
          Game log · {windowKey} · resultado real por jogo (verde Over, vermelho Under, cinza Push)
        </p>
        {shown.length ? (
          <HistoryVsLine games={shown} line={rateLine} height={240} mean={selected?.mean} median={selected?.median} />
        ) : (
          <EmptyState title="Nenhum jogo atende a esse recorte" />
        )}
      </div>

      <dl className="tabular grid grid-cols-3 gap-3 text-sm sm:grid-cols-6">
        {(
          [
            ["Temporada", num(profile.season_mean)],
            ["Últ. 5", num(profile.last5)],
            ["Últ. 10", num(profile.last10)],
            ["Últ. 15", num(profile.last15)],
            ["Desvio", num(profile.std)],
            ["Consistência", pct(profile.consistency, 0)],
            ["Jogos", String(profile.season_games)],
            ["Minutos (10)", num(profile.minutes_last10, 0)],
            ["Uso (10)", profile.usage_last10 ? `${num(profile.usage_last10, 0)}%` : "—"],
          ] as const
        ).map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className={cn("font-medium")}>{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-xs text-muted-foreground">
        Sem linha digitada, vale a linha da casa de hoje; sem cotação, a referência estatística da plataforma (média
        arredondada + 0,5).
      </p>

      <label className="flex flex-wrap items-center gap-2 border-t border-border pt-4 text-sm">
        Comparar com a defesa de
        <select value={defense ?? ""} onChange={(e) => setChosenDefense(e.target.value)} className="rounded-lg border border-input bg-background px-2.5 py-1.5 text-sm">
          {!data.opponent && <option value="">Escolha um time</option>}
          {data.filter_options.teams.map((team) => (
            <option key={team} value={team}>
              {team}
              {team === data.opponent ? " (hoje)" : ""}
            </option>
          ))}
        </select>
        <span className="text-xs text-muted-foreground">Vale para zonas, tipos de jogada e jogadores semelhantes.</span>
      </label>

      <div className="space-y-2">
        <h3 className="text-sm font-semibold">Zonas de arremesso</h3>
        <ShotZones playerId={data.player_id} opponent={defense} />
      </div>

      <div className="space-y-2 border-t border-border pt-4">
        <h3 className="text-sm font-semibold">Tipos de jogada</h3>
        <PlayTypes playerId={data.player_id} opponent={defense} />
      </div>

      <div className="space-y-2 border-t border-border pt-4">
        <h3 className="text-sm font-semibold">Jogadores semelhantes</h3>
        <SimilarPlayers playerId={data.player_id} market={market} marketLabel={data.market_label} opponent={defense} />
      </div>
    </div>
  );
}
