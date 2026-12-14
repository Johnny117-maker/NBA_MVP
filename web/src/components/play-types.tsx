"use client";

import { ErrorState, LoadingGrid } from "@/components/common";
import { useApi } from "@/lib/api";
import { num, pct } from "@/lib/format";
import { cn } from "@/lib/utils";

interface PlayType {
  play_type: string;
  label: string;
  games: number;
  possessions: number;
  points: number;
  points_per_game: number;
  points_share: number;
  ppp: number;
  frequency: number;
  percentile: number;
  opp_ppp?: number | null;
  opp_rank?: number | null;
  opp_teams?: number | null;
}

interface PlayTypesData {
  season: string;
  play_types: PlayType[];
  opponent: string | null;
}

/** Posição da defesa: terço que mais cede = verde (favorece o ataque), terço que menos cede = vermelho. */
function rankTone(rank: number, teams: number) {
  if (rank <= teams / 3) return "bg-positive/20 text-positive";
  if (rank > (2 * teams) / 3) return "bg-negative/20 text-negative";
  return "bg-muted text-muted-foreground";
}

export function PlayTypes({ playerId, opponent }: { playerId: number; opponent: string | null }) {
  const query = `/api/players/${playerId}/play-types${opponent ? `?opponent=${opponent}` : ""}`;
  const { data, error, loading, reload } = useApi<PlayTypesData>(query);

  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return loading ? <LoadingGrid rows={1} /> : null;
  if (!data.play_types.length)
    return <p className="text-sm text-muted-foreground">Sem dados de tipo de jogada para este jogador (a NBA só publica acima de um mínimo de posses).</p>;
  const max = Math.max(...data.play_types.map((p) => p.points_per_game));

  return (
    <div className="space-y-2">
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="tabular w-full text-xs whitespace-nowrap">
          <thead>
            <tr className="border-b border-border text-muted-foreground">
              {["Tipo de jogada", "Pontos por jogo", "Freq.", "Pts/posse", "Percentil", ...(data.opponent ? [`Defesa ${data.opponent}`] : [])].map((h, i) => (
                <th key={h} className={cn("px-2 py-1.5 font-medium", i ? "text-right" : "text-left")}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.play_types.map((p) => (
              <tr key={p.play_type} className="border-b border-border/60 last:border-0">
                <td className="px-2 py-1.5 font-medium">{p.label}</td>
                <td className="px-2 py-1.5">
                  <div className="flex items-center justify-end gap-2">
                    <span className="hidden h-1.5 w-24 overflow-hidden rounded-full bg-muted sm:block" aria-hidden>
                      <span className="block h-full rounded-full bg-chart-1" style={{ width: `${(p.points_per_game / max) * 100}%` }} />
                    </span>
                    <span className="w-8 text-right font-semibold">{num(p.points_per_game)}</span>
                    <span className="w-9 text-right text-muted-foreground">{pct(p.points_share, 0)}</span>
                  </div>
                </td>
                <td className="px-2 py-1.5 text-right">{pct(p.frequency, 0)}</td>
                <td className="px-2 py-1.5 text-right">{num(p.ppp, 2)}</td>
                <td className="px-2 py-1.5 text-right text-muted-foreground">{pct(p.percentile, 0)}</td>
                {data.opponent && (
                  <td className="px-2 py-1.5 text-right">
                    {p.opp_rank != null && p.opp_teams ? (
                      <span className={cn("rounded px-1.5 py-0.5", rankTone(p.opp_rank, p.opp_teams))} title={`Cede ${num(p.opp_ppp, 2)} pts/posse`}>
                        #{p.opp_rank}
                      </span>
                    ) : (
                      "—"
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted-foreground">
        Fonte: Synergy via stats.nba.com (não oficial), temporada {data.season}. Percentil = eficiência
        do jogador no tipo contra a liga. Defesa: #1 = cede mais pontos por posse naquele tipo (verde favorece o ataque).
      </p>
    </div>
  );
}
