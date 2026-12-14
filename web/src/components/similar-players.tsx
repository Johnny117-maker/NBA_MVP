"use client";

import Link from "next/link";

import { ErrorState, LoadingGrid } from "@/components/common";
import { useApi } from "@/lib/api";
import { num, pct, shortDate, signedPct } from "@/lib/format";
import { cn } from "@/lib/utils";

interface SimilarPlayer {
  player_id: number;
  player_name: string;
  team: string;
  position?: string | null;
  games: number;
  minutes: number;
  pts: number;
  reb: number;
  ast: number;
  market_mean: number;
  market_last5: number;
  similarity: number;
}

interface VersusGame {
  game_date: string;
  player_id: number;
  player_name: string;
  team: string;
  value: number;
  season_mean: number;
  diff_pct: number | null;
  line: number | null;
  side: "Over" | "Under" | "Push" | null;
}

interface SimilarData {
  season: string;
  market: string;
  opponent: string | null;
  players: SimilarPlayer[];
  versus: VersusGame[];
  summary: { games: number; above_own_mean: number; mean_diff_pct: number | null; with_line: number; over: number; under: number } | null;
}

const th = "px-2 py-1.5 font-medium";
const td = "px-2 py-1.5";

export function SimilarPlayers({ playerId, market, marketLabel, opponent }: { playerId: number; market: string; marketLabel: string; opponent: string | null }) {
  const query = `/api/players/${playerId}/similar?market=${market}${opponent ? `&opponent=${opponent}` : ""}`;
  const { data, error, loading, reload } = useApi<SimilarData>(query);

  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return loading ? <LoadingGrid rows={1} /> : null;
  if (!data.players.length) return <p className="text-sm text-muted-foreground">Amostra insuficiente para comparar este jogador.</p>;
  const s = data.summary;
  const hasPosition = data.players.some((p) => p.position);

  return (
    <div className="space-y-4">
      <p className="text-xs text-muted-foreground">
        Perfil da temporada {data.season}: minutos, produção por 36 minutos e distribuição de arremessos por zona. Similaridade = fração dos
        jogadores elegíveis (≥10 jogos, ≥15 min) mais distantes do que ele. Descreve estilo e papel, não garante o próximo jogo.
      </p>
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="tabular w-full text-xs whitespace-nowrap">
          <thead>
            <tr className="border-b border-border text-muted-foreground">
              {["Jogador", ...(hasPosition ? ["Pos."] : []), "Simil.", "J", "Min", "PTS", "REB", "AST", `${marketLabel} (temp.)`, "Últ. 5"].map((h, i) => (
                <th key={h} className={cn(th, i ? "text-right" : "text-left")}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.players.map((p) => (
              <tr key={p.player_id} className="border-b border-border/60 last:border-0">
                <td className={td}>
                  <Link href={`/props?player=${p.player_id}`} className="font-medium hover:underline">
                    {p.player_name}
                  </Link>{" "}
                  <span className="text-muted-foreground">{p.team}</span>
                </td>
                {hasPosition && <td className={cn(td, "text-right")}>{p.position ?? "—"}</td>}
                <td className={cn(td, "text-right")}>{pct(p.similarity, 1)}</td>
                <td className={cn(td, "text-right")}>{p.games}</td>
                <td className={cn(td, "text-right")}>{num(p.minutes, 0)}</td>
                <td className={cn(td, "text-right")}>{num(p.pts)}</td>
                <td className={cn(td, "text-right")}>{num(p.reb)}</td>
                <td className={cn(td, "text-right")}>{num(p.ast)}</td>
                <td className={cn(td, "text-right font-medium")}>{num(p.market_mean)}</td>
                <td className={cn(td, "text-right", p.market_last5 > p.market_mean ? "text-positive" : "text-muted-foreground")}>{num(p.market_last5)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {data.opponent && s && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h4 className="text-sm font-semibold">
              Semelhantes contra {data.opponent} · {marketLabel}
            </h4>
            {s.games > 0 && (
              <p className="tabular text-xs text-muted-foreground">
                {s.above_own_mean}/{s.games} acima da própria média · diferença média {signedPct(s.mean_diff_pct)}
                {s.with_line > 0 && ` · contra a linha real: ${s.over} Over, ${s.under} Under em ${s.with_line}`}
              </p>
            )}
          </div>
          {data.versus.length ? (
            <div className="overflow-x-auto rounded-lg border border-border">
              <table className="tabular w-full text-xs whitespace-nowrap">
                <thead>
                  <tr className="border-b border-border text-muted-foreground">
                    {["Data", "Jogador", "Resultado", "Média própria", "Dif.", "Linha real", "O/U"].map((h, i) => (
                      <th key={h} className={cn(th, i > 1 ? "text-right" : "text-left")}>
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.versus.map((g) => (
                    <tr key={`${g.game_date}-${g.player_id}`} className="border-b border-border/60 last:border-0">
                      <td className={td}>{shortDate(g.game_date)}</td>
                      <td className={td}>
                        {g.player_name} <span className="text-muted-foreground">{g.team}</span>
                      </td>
                      <td className={cn(td, "text-right font-medium")}>{num(g.value, 0)}</td>
                      <td className={cn(td, "text-right text-muted-foreground")}>{num(g.season_mean)}</td>
                      <td className={cn(td, "text-right", (g.diff_pct ?? 0) >= 0 ? "text-positive" : "text-negative")}>{signedPct(g.diff_pct, 0)}</td>
                      <td className={cn(td, "text-right")}>{g.line != null ? num(g.line) : "sem linha"}</td>
                      <td
                        className={cn(
                          td,
                          "text-right",
                          g.side === "Over" ? "text-positive" : g.side === "Under" ? "text-negative" : "text-muted-foreground",
                        )}
                      >
                        {g.side ?? "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">Nenhum dos semelhantes enfrentou {data.opponent} nesta temporada.</p>
          )}
          <p className="text-xs text-muted-foreground">
            Linha real = a mais cotada pelas casas no dia, quando registrada (o histórico de linhas começa em 03/12).
          </p>
        </div>
      )}
    </div>
  );
}
