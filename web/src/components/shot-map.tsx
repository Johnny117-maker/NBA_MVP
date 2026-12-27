"use client";

import { useState } from "react";

import { ErrorState, LoadingGrid } from "@/components/common";
import { useApi } from "@/lib/api";
import { num, pct, shortDate } from "@/lib/format";
import { cn } from "@/lib/utils";

interface ShotMapData {
  season: string | null;
  last_game: string | null;
  /** Décimos de pé, cesta em (0, 0), vista de quem ataca. */
  shots: { x: number; y: number; made: boolean; points: number; kind: string; date: string; opponent: string }[];
  types: { kind: string; points: number; attempts: number; makes: number; league_fg_pct: number | null }[];
}

export function ShotMap({ playerId, threes }: { playerId: number; threes: boolean }) {
  const [recent, setRecent] = useState(false);
  const { data, error, loading, reload } = useApi<ShotMapData>(`/api/players/${playerId}/shot-map?threes=${threes}${recent ? "&last=10" : ""}`);

  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return loading ? <LoadingGrid rows={1} /> : null;
  if (!data.season) return <p className="text-sm text-muted-foreground">Sem arremessos coletados para este jogador.</p>;
  const made = data.shots.filter((s) => s.made).length;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <span className="flex flex-wrap items-center gap-3">
          <span className="flex items-center gap-1.5"><i className="size-2.5 rounded-full bg-positive" /> Acertou ({made})</span>
          <span className="flex items-center gap-1.5"><i className="size-2.5 rounded-full border-2 border-negative" /> Errou ({data.shots.length - made})</span>
          <span>Jogos até {shortDate(data.last_game!)}</span>
        </span>
        <div className="flex rounded-lg border border-border p-0.5" role="radiogroup" aria-label="Período dos arremessos">
          {([[false, "Temporada"], [true, "Últimos 10 jogos"]] as const).map(([key, label]) => (
            <button key={label} role="radio" aria-checked={recent === key} onClick={() => setRecent(key)}
              className={cn("rounded-md px-2.5 py-1", recent === key && "bg-accent font-medium text-foreground")}>
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
        <svg viewBox="-252 -54.5 504 479" className="w-full max-w-md" role="img" aria-label={`Mapa de ${data.shots.length} arremessos, ${made} certos`}>
          <g fill="none" stroke="var(--foreground)" strokeOpacity={0.35} strokeWidth={2}>
            <rect x={-250} y={-52.5} width={500} height={475} />
            <rect x={-80} y={-52.5} width={160} height={190} />
            <path d="M -60 137.5 A 60 60 0 0 0 60 137.5 M -40 0 A 40 40 0 0 0 40 0 M -30 -12.5 H 30 M -220 -52.5 V 89.5 A 237.5 237.5 0 0 0 220 89.5 V -52.5" />
            <circle r={7.5} />
          </g>
          {/* Os certos por cima, para não sumirem perto da cesta. */}
          {data.shots.toSorted((a, b) => Number(a.made) - Number(b.made)).map((s, i) => (
            <circle key={i} cx={s.x} cy={s.y} r={4.5} strokeWidth={1.5} fill={s.made ? "var(--positive)" : "transparent"} stroke={s.made ? "var(--card)" : "var(--negative)"}>
              <title>{`${s.kind} de ${s.points} contra ${s.opponent}, ${shortDate(s.date)}: ${s.made ? "acertou" : "errou"}`}</title>
            </circle>
          ))}
        </svg>
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="tabular w-full text-xs whitespace-nowrap">
            <thead>
              <tr className="border-b border-border text-muted-foreground">
                {["Tipo de arremesso", "Uso", "Conv./Tent.", "Acerto", "Liga"].map((h, i) => (
                  <th key={h} className={cn("px-2 py-1.5 font-medium", i ? "text-right" : "text-left")}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.types.map((t) => (
                <tr key={`${t.kind}-${t.points}`} className="border-b border-border/60 last:border-0">
                  <td className="px-2 py-1.5">{t.kind} de {num(t.points, 0)}</td>
                  <td className="px-2 py-1.5 text-right">{pct(t.attempts / data.shots.length, 0)}</td>
                  <td className="px-2 py-1.5 text-right">{t.makes}/{t.attempts}</td>
                  <td className="px-2 py-1.5 text-right font-medium">{pct(t.makes / t.attempts, 0)}</td>
                  <td className="px-2 py-1.5 text-right text-muted-foreground">{pct(t.league_fg_pct, 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
