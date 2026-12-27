"use client";

import { useState } from "react";

import { HistoryVsLine } from "@/components/charts";
import { DecimalField, EmptyState, ErrorState, LoadingGrid, StatTile } from "@/components/common";
import { type FilterOptions, filterQuery, GameFilters, NO_FILTERS } from "@/components/game-filters";
import { PlayTypes } from "@/components/play-types";
import { ShotMap } from "@/components/shot-map";
import { ShotZones } from "@/components/shot-zones";
import { SimilarPlayers } from "@/components/similar-players";
import { type Comparison, SourceComparison } from "@/components/source-comparison";
import { type GameRow, type Profile, type RecentGame, useApi } from "@/lib/api";
import { ageLabel, num, parseDecimal, pct, signedPct } from "@/lib/format";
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
  comparison: Comparison | null;
  opponent: string | null;
  /** O que cada time cede por jogo neste mercado; rank 1 = cede mais. */
  defenses: Record<string, { allowed: number; last10: number; rank: number; vs_league: number }>;
  /** Desfalques dos dois times no jogo de hoje. */
  injuries: GameRow["injuries"];
  /** null = sem boletim válido. */
  injury_updated_at: string | null;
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
  const [oddsText, setOddsText] = useState("");
  const [windowKey, setWindowKey] = useState("L15");
  const [filters, setFilters] = useState(NO_FILTERS);
  const [chosenDefense, setChosenDefense] = useState<string | null>(null);
  const line = parseDecimal(lineText, 2);
  const odds = parseDecimal(oddsText, 3) ?? 0;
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
  const allowed = defense ? data.defenses?.[defense] : undefined; // `?.`: API aberta antes da atualização não manda o campo
  const historyLabel = filterQuery(filters) ? "Jogos do recorte" : "Temporada";

  return (
    <div className="space-y-4 rounded-xl border border-border bg-card p-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs text-muted-foreground">{data.team}</p>
          <h2 className="text-xl font-semibold">{data.player_name}</h2>
          {data.opponent && <p className="text-xs text-muted-foreground">Jogo de hoje contra {data.opponent}</p>}
        </div>
        <div className="flex w-72 items-start gap-2">
          <DecimalField label="Linha da sua casa" value={lineText} onChange={setLineText} error={lineText && line === null ? "Digite um número, como 28,5." : null} />
          <DecimalField label="Odd da sua casa" value={oddsText} onChange={setOddsText}
            error={oddsText && odds <= 1 && !/^1[.,]?$/.test(oddsText.trim()) ? "Digite uma odd maior que 1, como 1,87." : null} />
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
              setLineText(""); // a linha e a odd digitadas valem só para o mercado em que foram digitadas
              setOddsText("");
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

      <div className="grid grid-cols-1 items-start gap-3 lg:grid-cols-[minmax(0,14rem)_minmax(0,1fr)]">
        <StatTile
          label="Projeção (não é resultado)"
          value={num(p?.mean)}
          detail={p ? `${p.model} · 80%: ${num(p.low, 0)}–${num(p.high, 0)} · ${num(p.minutes, 0)} min` : "Sem projeção"}
        />
        {p && data.comparison && (
          <SourceComparison
            data={data.comparison}
            line={p.line}
            lineSource={p.line_source}
            model={{ label: p.model, over: p.over, under: p.under, rawOver: p.raw_over }}
            history={seasonRate ? { label: historyLabel, games: seasonRate.games, over: seasonRate.over, under: seasonRate.under } : null}
          />
        )}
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
        {odds > 1 && (
          <p className="text-sm" role="status">
            A odd {num(odds, 2)} empata com <strong className="tabular">{pct(1 / odds)}</strong> de acerto.
            {p && ` Nesta linha, o modelo dá ${pct(p.over)} para o Over e ${pct(p.under)} para o Under.`}
          </p>
        )}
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
        <span className="text-xs text-muted-foreground">Vale para a defesa no mercado, zonas, tipos de jogada e jogadores semelhantes.</span>
      </label>

      {allowed && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">{data.market_label} que {defense} cede</h3>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <StatTile label="Por jogo" value={num(allowed.allowed)} />
            <StatTile label="Últimos 10 jogos" value={num(allowed.last10)} />
            <StatTile label="Contra a média da liga" value={signedPct(allowed.vs_league)} />
            <StatTile label="Posição" value={`${allowed.rank}º`} detail="1º é quem mais cede; time todo, não por posição" />
          </div>
        </div>
      )}

      {data.opponent && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Lesões no jogo de hoje</h3>
          {!data.injury_updated_at ? (
            <p className="text-sm text-muted-foreground">Sem boletim válido agora. Isso não quer dizer que todos estão bem.</p>
          ) : (
            <>
              {data.injuries.length === 0 && <p className="text-sm text-muted-foreground">Ninguém fora ou em dúvida no boletim.</p>}
              <ul className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
                {data.injuries.map((i) => (
                  <li key={`${i.team}-${i.player}`} className={cn("flex justify-between gap-3", i.player === data.player_name && "font-semibold")}>
                    <span>{i.player} <span className="text-xs text-muted-foreground">{i.team}</span></span>
                    <span className={i.status === "Fora" ? "text-negative" : "text-grade-moderate"}>{i.status}</span>
                  </li>
                ))}
              </ul>
              <p className="text-xs text-muted-foreground">Boletim {ageLabel(data.injury_updated_at)}. Muda até a hora do jogo.</p>
            </>
          )}
        </div>
      )}

      <div className="space-y-2">
        <h3 className="text-sm font-semibold">Zonas de arremesso</h3>
        <ShotZones playerId={data.player_id} opponent={defense} />
      </div>

      <div className="space-y-2 border-t border-border pt-4">
        <h3 className="text-sm font-semibold">{market === "fg3m" ? "Mapa de arremessos de 3" : "Mapa de arremessos"}</h3>
        <ShotMap playerId={data.player_id} threes={market === "fg3m"} />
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
