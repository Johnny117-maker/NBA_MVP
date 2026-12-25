"use client";

import { useState } from "react";

import { ErrorState, LoadingGrid } from "@/components/common";
import { useApi } from "@/lib/api";
import { num, pct, signed } from "@/lib/format";
import { cn } from "@/lib/utils";

interface Zone {
  shot_zone_basic: string;
  zone_label: string;
  attempts: number;
  makes: number;
  points: number;
  fg_pct: number;
  frequency: number;
  points_share: number;
  points_per_shot: number;
  league_fg_pct: number;
  diff_fg_pct: number;
  shrunk_fg_pct: number;
  points_per_game: number;
  attempts_against?: number | null;
  fg_pct_against?: number | null;
  points_per_game_against?: number | null;
  league_points_per_game_against?: number | null;
  /** Pontos por jogo que a defesa tende a somar (ou tirar) do jogador na zona. */
  matchup_points?: number | null;
  rank?: number | null;
  teams?: number | null;
}

/** Mesmos campos de uma zona; aqui `fg_pct` é o aproveitamento nos lances livres. */
type FreeThrows = Omit<Zone, "shot_zone_basic" | "points" | "frequency" | "points_per_shot" | "shrunk_fg_pct">;

interface ShotZonesData {
  season: string | null;
  games: number;
  attempts: number;
  zones: Zone[];
  opponent: string | null;
  matchup_total: number | null;
  free_throws: FreeThrows | null;
}

// Meia quadra em décimos de pé, cesta em (0, 52,5) e linha de fundo no topo (medidas oficiais da NBA).
const ARC = "A 237.5 237.5 0 0 0 220 142";
const SHAPES: Record<string, { d: string; label: [number, number] }> = {
  "Above the Break 3": { d: "M -250 0 H 250 V 345 H -250 Z", label: [0, 318] },
  "Mid-Range": { d: `M -220 0 V 142 ${ARC} V 0 Z`, label: [-150, 150] },
  "Left Corner 3": { d: "M -250 0 H -220 V 142 H -250 Z", label: [-235, 80] },
  "Right Corner 3": { d: "M 220 0 H 250 V 142 H 220 Z", label: [235, 80] },
  "In The Paint (Non-RA)": { d: "M -80 0 H 80 V 190 H -80 Z", label: [0, 150] },
  "Restricted Area": { d: "M -40 0 V 52.5 A 40 40 0 0 0 40 52.5 V 0 Z", label: [0, 74] },
};

type Mode = "confronto" | "jogador" | "defesa";

const FULL_COLOR_POINTS = 0.5; // efeito por jogo numa zona que já pinta a cor cheia

/** Arredonda antes de formatar, para um efeito mínimo não aparecer como "-0,0". */
const effect = (value: number, digits: number) => signed(Number(value.toFixed(digits)) || 0, digits);

/** Cor da zona: verde favorece o arremessador, vermelho desfavorece; a força segue o tamanho da diferença. */
function zoneFill(zone: Zone | undefined, mode: Mode): string {
  if (!zone) return "var(--muted)";
  let score: number | null;
  if (mode === "jogador") {
    // FG% suavizado (puxado para a liga em amostra pequena) contra a liga: ±10 p.p. = cor cheia.
    score = (zone.shrunk_fg_pct - zone.league_fg_pct) / 0.1;
  } else if (mode === "confronto") {
    // Efeito que aparece como 0,0 fica neutro: cor ali sugeriria uma vantagem que não existe.
    if (zone.matchup_points == null || effect(zone.matchup_points, 1) === effect(0, 1)) return "var(--muted)";
    score = zone.matchup_points / FULL_COLOR_POINTS;
  } else {
    if (zone.rank == null || !zone.teams || zone.teams < 2) return "var(--muted)";
    score = 1 - (2 * (zone.rank - 1)) / (zone.teams - 1); // rank 1 = +1, último = −1
  }
  const strength = Math.min(1, Math.abs(score));
  const color = score >= 0 ? "var(--positive)" : "var(--negative)";
  return `color-mix(in oklab, ${color} ${Math.round(18 + 62 * strength)}%, var(--card))`;
}

function Court({ zones, mode }: { zones: Map<string, Zone>; mode: Mode }) {
  const line = { fill: "none", stroke: "var(--foreground)", strokeOpacity: 0.55, strokeWidth: 2 };
  return (
    <svg viewBox="-252 -2 504 349" className="w-full max-w-md" role="img" aria-label="Zonas de arremesso na meia quadra">
      {Object.entries(SHAPES).map(([key, shape]) => (
        <path key={key} d={shape.d} fill={zoneFill(zones.get(key), mode)} stroke="var(--background)" strokeWidth={2}>
          <title>{zones.get(key)?.zone_label ?? key}</title>
        </path>
      ))}
      {/* Linhas da quadra por cima das zonas */}
      <rect x={-250} y={0} width={500} height={345} {...line} />
      <path d={`M -220 0 V 142 ${ARC} V 0`} {...line} />
      <rect x={-80} y={0} width={160} height={190} {...line} />
      <path d="M -60 190 A 60 60 0 0 0 60 190" {...line} />
      <path d="M -40 52.5 A 40 40 0 0 0 40 52.5" {...line} />
      <line x1={-30} y1={40} x2={30} y2={40} {...line} />
      <circle cx={0} cy={52.5} r={7.5} {...line} />
      {Object.entries(SHAPES).map(([key, shape]) => {
        const zone = zones.get(key);
        if (!zone) return null;
        const corner = key.includes("Corner");
        const [x, y] = shape.label;
        const [top, bottom] =
          mode === "confronto"
            ? [num(zone.points_per_game), zone.matchup_points != null ? effect(zone.matchup_points, 1) : "—"]
            : mode === "defesa"
              ? [zone.points_per_game_against != null ? num(zone.points_per_game_against) : "—", zone.rank != null ? `${zone.rank}º` : "—"]
              : [pct(zone.frequency, 0), pct(zone.fg_pct, 0)];
        return (
          <text key={key} x={x} y={y} textAnchor="middle" fontSize={corner ? 13 : 18} fill="var(--foreground)" fontWeight={600}>
            <tspan x={x}>{top}</tspan>
            <tspan x={x} dy={corner ? 14 : 17} fontSize={corner ? 12 : 15} fontWeight={400}>
              {bottom}
            </tspan>
          </text>
        );
      })}
    </svg>
  );
}

export function ShotZones({ playerId, opponent }: { playerId: number; opponent: string | null }) {
  const [chosen, setMode] = useState<Mode>("confronto");
  const query = `/api/players/${playerId}/shots${opponent ? `?opponent=${opponent}` : ""}`;
  const { data, error, loading, reload } = useApi<ShotZonesData>(query);

  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return loading ? <LoadingGrid rows={1} /> : null;
  if (!data.zones.length) return <p className="text-sm text-muted-foreground">Sem arremessos coletados para este jogador.</p>;
  const zones = new Map(data.zones.map((z) => [z.shot_zone_basic, z]));
  const hasDefense = data.opponent != null && data.zones.some((z) => z.rank != null);
  const mode = hasDefense ? chosen : "jogador";
  const free = data.free_throws;
  const freeEffect = free?.matchup_points ?? null;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <span>
          Temporada {data.season} · {data.attempts} arremessos em {data.games} jogos
        </span>
        {hasDefense && (
          <div className="flex rounded-lg border border-border p-0.5" role="radiogroup" aria-label="Cor das zonas">
            {(
              [
                ["confronto", "Confronto"],
                ["jogador", "Jogador vs liga"],
                ["defesa", `Defesa ${data.opponent}`],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                role="radio"
                aria-checked={mode === key}
                onClick={() => setMode(key)}
                className={cn("rounded-md px-2.5 py-1", mode === key ? "bg-accent font-medium text-foreground" : "")}
              >
                {label}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
        <div className="space-y-1">
          <Court zones={zones} mode={mode} />
          <p className="text-xs text-muted-foreground">
            {mode === "jogador"
              ? "Número de cima: % das tentativas na zona. De baixo: FG%. Verde = acima da liga (FG% suavizado pela amostra)."
              : mode === "defesa"
                ? `Número de cima: pontos que ${data.opponent} cede por jogo na zona. De baixo: posição na liga (1º = cede mais). Verde favorece o arremessador.`
                : `Número de cima: pontos do jogador por jogo na zona. De baixo: quanto a defesa de ${data.opponent} tende a somar ou tirar ali.`}
          </p>
          {hasDefense && data.matchup_total != null && (
            <p className="text-sm">
              Efeito somado da defesa: <strong className="tabular">{effect(data.matchup_total, 1)} pts por jogo</strong>
              <span className="block text-xs text-muted-foreground">
                {freeEffect != null
                  ? `Arremessos ${effect(data.matchup_total - freeEffect, 2)} e lances livres ${effect(freeEffect, 2)}. `
                  : "Só arremessos, sem lances livres. "}
                É um ajuste pequeno, já reduzido pela amostra, e não entra na projeção.
              </span>
            </p>
          )}
        </div>
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="tabular w-full text-xs whitespace-nowrap">
            <thead>
              <tr className="border-b border-border text-muted-foreground">
                {["Zona", "Conv./Tent.", "Acerto", "Liga", "% pts", ...(hasDefense ? [`${data.opponent} cede`, "Efeito"] : [])].map((h, i) => (
                  <th key={h} className={cn("px-2 py-1.5 font-medium", i ? "text-right" : "text-left")}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[...data.zones, ...(free ? [free] : [])].map((z) => (
                <tr key={z.zone_label} className="border-b border-border/60 last:border-0">
                  <td className="px-2 py-1.5">{z.zone_label}</td>
                  <td className="px-2 py-1.5 text-right">
                    {z.makes}/{z.attempts}
                  </td>
                  <td className={cn("px-2 py-1.5 text-right font-medium", z.diff_fg_pct >= 0 ? "text-positive" : "text-negative")}>
                    {pct(z.fg_pct, 0)}
                  </td>
                  <td className="px-2 py-1.5 text-right text-muted-foreground" title={`${signed(z.diff_fg_pct * 100)} p.p. vs liga`}>
                    {pct(z.league_fg_pct, 0)}
                  </td>
                  <td className="px-2 py-1.5 text-right">{pct(z.points_share, 0)}</td>
                  {hasDefense && (
                    <>
                      <td className="px-2 py-1.5 text-right" title={`Pontos por jogo, posição entre ${z.teams} times (1º = cede mais). Média da liga: ${num(z.league_points_per_game_against)}`}>
                        {z.points_per_game_against != null ? `${num(z.points_per_game_against)} · ${z.rank}º` : "—"}
                      </td>
                      <td className="px-2 py-1.5 text-right font-medium">{z.matchup_points != null ? effect(z.matchup_points, 2) : "—"}</td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
