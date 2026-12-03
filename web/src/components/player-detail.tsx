"use client";

import { useState } from "react";

import { HistoryVsLine } from "@/components/charts";
import { ErrorState, LoadingGrid, StatTile } from "@/components/common";
import { type Profile, useApi } from "@/lib/api";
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
  } | null;
  hit_rate: { line: number; over: number; games: number } | null;
}

export function PlayerDetailPanel({ playerId, initialMarket = "pts" }: { playerId: number; initialMarket?: string }) {
  const [market, setMarket] = useState(initialMarket);
  const [lineText, setLineText] = useState("");
  const parsedLine = Number(lineText.replace(",", "."));
  const line = lineText && Number.isFinite(parsedLine) ? parsedLine : null;
  const query = `/api/players/${playerId}?market=${market}${line !== null ? `&line=${line}` : ""}`;
  const { data, error, loading, reload } = useApi<PlayerDetail>(query);

  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return loading ? <LoadingGrid rows={2} /> : null;
  const p = data.projection;
  const profile = data.profile;

  return (
    <div className="space-y-4 rounded-xl border border-border bg-card p-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs text-muted-foreground">{data.team}</p>
          <h2 className="text-xl font-semibold">{data.player_name}</h2>
        </div>
        <div className="flex gap-2">
          <select value={market} onChange={(e) => setMarket(e.target.value)} aria-label="Mercado" className="rounded-lg border border-input bg-background px-3 py-1.5 text-sm">
            {Object.entries(data.markets).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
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

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile label="Projeção" value={num(p?.mean)} detail={p ? `80%: ${num(p.low, 0)}–${num(p.high, 0)} · ${num(p.minutes, 0)} min` : "Sem projeção"} />
        <StatTile
          label={p ? `Over ${num(p.line)}` : "Over"}
          value={pct(p?.over)}
          detail={p ? `${p.line_source} · bruta ${pct(p.raw_over)}` : undefined}
        />
        <StatTile label={p ? `Under ${num(p.line)}` : "Under"} value={pct(p?.under)} detail="Probabilidade estimada, não odd" />
        <StatTile
          label="Acima da linha (últimos jogos)"
          value={data.hit_rate ? `${data.hit_rate.over}/${data.hit_rate.games}` : "—"}
          detail="Frequência histórica, sem ajuste de contexto"
        />
      </div>

      <HistoryVsLine games={profile.recent} line={p?.line ?? line} height={200} />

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
        Sem odd informada, a linha é a referência estatística da plataforma (média arredondada + 0,5), não a linha de
        uma casa.
      </p>
    </div>
  );
}
