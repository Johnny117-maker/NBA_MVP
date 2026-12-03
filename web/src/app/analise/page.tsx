"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { FormDots } from "@/components/charts";
import { Disclaimer, EmptyState, ErrorState, LoadingGrid, PageHeader, Section, StatTile } from "@/components/common";
import { OpportunityCard } from "@/components/opportunity-card";
import { type Card, type GameRow, type TeamBrief, useApi } from "@/lib/api";
import { num, pct, shortDate, signed, tipoff } from "@/lib/format";
import { cn } from "@/lib/utils";

type GameDetail = GameRow & { cards: Card[]; readings: Card[] };

const ROWS: { key: keyof TeamBrief; label: string; digits?: number; better: "high" | "low" | null }[] = [
  { key: "record", label: "Campanha", better: null },
  { key: "last10", label: "Últimos 10", better: null },
  { key: "ortg", label: "Offensive Rating", better: "high" },
  { key: "drtg", label: "Defensive Rating", better: "low" },
  { key: "net", label: "Net Rating", better: "high" },
  { key: "net_last10", label: "Net Rating (últ. 10)", better: "high" },
  { key: "pace", label: "Pace (posses/48 min)", better: null },
  { key: "home_record", label: "Em casa", better: null },
  { key: "away_record", label: "Fora", better: null },
];

function Comparison({ away, home }: { away: TeamBrief; home: TeamBrief }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card">
      <table className="tabular w-full text-sm">
        <thead>
          <tr className="border-b border-border text-xs text-muted-foreground">
            <th className="px-4 py-2 text-left font-medium">Métrica</th>
            <th className="px-4 py-2 text-right font-medium">{away.team}</th>
            <th className="px-4 py-2 text-right font-medium">{home.team}</th>
          </tr>
        </thead>
        <tbody>
          {ROWS.map(({ key, label, better }) => {
            const a = away[key];
            const h = home[key];
            const numeric = typeof a === "number" && typeof h === "number";
            const awayBetter = numeric && better && (better === "high" ? a > h : a < h);
            const homeBetter = numeric && better && (better === "high" ? h > a : h < a);
            return (
              <tr key={key} className="border-b border-border/60 last:border-0">
                <td className="px-4 py-2 text-muted-foreground">{label}</td>
                <td className={cn("px-4 py-2 text-right", awayBetter && "font-semibold text-positive")}>{numeric ? num(a as number) : String(a)}</td>
                <td className={cn("px-4 py-2 text-right", homeBetter && "font-semibold text-positive")}>{numeric ? num(h as number) : String(h)}</td>
              </tr>
            );
          })}
          <tr>
            <td className="px-4 py-2 text-muted-foreground">Forma</td>
            <td className="px-4 py-2 text-right">
              <FormDots form={away.form} />
            </td>
            <td className="px-4 py-2 text-right">
              <FormDots form={home.form} />
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function Analysis() {
  const params = useSearchParams();
  const router = useRouter();
  const games = useApi<GameRow[]>("/api/games");
  const selected = params.get("game") ?? games.data?.[0]?.game_key ?? null;
  const detail = useApi<GameDetail>(selected ? `/api/games/${encodeURIComponent(selected)}` : null);
  const g = detail.data;
  const p = g?.projection;

  return (
    <>
      <PageHeader
        eyebrow="Game Analysis"
        title={g ? `${g.away} @ ${g.home}` : "Análise de partida"}
        description={g ? tipoff(g.tipoff) : "Escolha um jogo do dia."}
        actions={
          games.data && games.data.length > 0 ? (
            <select
              value={selected ?? ""}
              onChange={(e) => router.replace(`/analise?game=${encodeURIComponent(e.target.value)}`)}
              className="rounded-lg border border-input bg-card px-3 py-1.5 text-sm"
              aria-label="Jogo"
            >
              {games.data.map((game) => (
                <option key={game.game_key} value={game.game_key}>
                  {game.away} @ {game.home}
                </option>
              ))}
            </select>
          ) : null
        }
      />
      {(games.error || detail.error) && <ErrorState error={(games.error || detail.error)!} onRetry={detail.reload} />}
      {games.data?.length === 0 && <EmptyState title="Sem jogos hoje" />}
      {detail.loading && !g && <LoadingGrid rows={3} />}
      {g && (
        <>
          {p ? (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <StatTile label={`Vitória ${g.home}`} value={pct(p.home_win_probability, 0)} detail={`${g.away} ${pct(p.away_win_probability, 0)}`} />
              <StatTile label="Placar projetado" value={`${Math.round(p.away_points)}–${Math.round(p.home_points)}`} detail={`${g.away}–${g.home}`} />
              <StatTile label={`Margem ${g.home}`} value={signed(p.margin)} detail={`desvio típico ±${num(p.margin_sigma)}`} />
              <StatTile label="Total projetado" value={num(p.total)} detail={`desvio típico ±${num(p.total_sigma)}`} />
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">Sem projeção do modelo de times para este jogo.</p>
          )}

          <div className="grid gap-6 lg:grid-cols-5">
            <Section title="Comparação" className="lg:col-span-3">
              {g.home_team && g.away_team ? <Comparison away={g.away_team} home={g.home_team} /> : <p className="text-sm text-muted-foreground">Sem dados da temporada.</p>}
              <p className="text-xs text-muted-foreground">
                Ratings por 100 posses, estimadas do box score (FGA − OREB + TOV + 0,44 × FTA). Descanso: {g.away}{" "}
                {g.rest[g.away] ?? "—"} dia(s), {g.home} {g.rest[g.home] ?? "—"} dia(s).
              </p>
            </Section>
            <div className="space-y-6 lg:col-span-2">
              <Section title="Lesões e disponibilidade">
                {g.injuries.length ? (
                  <ul className="divide-y divide-border rounded-xl border border-border bg-card text-sm">
                    {g.injuries.map((i) => (
                      <li key={i.player} className="flex items-center justify-between px-3 py-2">
                        <span>
                          {i.player} <span className="text-xs text-muted-foreground">{i.team}</span>
                        </span>
                        <span className={cn("text-xs font-medium", i.status === "Fora" ? "text-negative" : "text-grade-moderate")}>{i.status}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted-foreground">Nenhum desfalque no boletim.</p>
                )}
              </Section>
              <Section title="Confrontos recentes" hint={`do ponto de vista de ${g.home}`}>
                {g.head_to_head.length ? (
                  <ul className="tabular space-y-1 text-sm">
                    {g.head_to_head.map((h) => (
                      <li key={h.date} className="flex justify-between rounded-lg bg-card px-3 py-1.5">
                        <span className="text-muted-foreground">
                          {shortDate(h.date)} · {h.season} · {h.home ? "casa" : "fora"}
                        </span>
                        <span className={h.win ? "text-positive" : "text-negative"}>
                          {h.pts}–{h.opp_pts}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted-foreground">Sem confrontos na base.</p>
                )}
                <p className="text-xs text-muted-foreground">Amostra pequena e elencos mudam: contexto, não previsão.</p>
              </Section>
            </div>
          </div>

          {p && p.factors.length > 0 && (
            <Section title="O que mais pesa na probabilidade">
              <div className="flex flex-wrap gap-2 text-xs">
                {p.factors.map((f) => (
                  <span key={f.name} className="rounded-full border border-border bg-card px-3 py-1">
                    {f.name} <strong className={f.value >= 0 ? "text-positive" : "text-negative"}>{signed(f.value, 2)}</strong>
                  </span>
                ))}
              </div>
            </Section>
          )}

          <Section title="Palpites desta partida" hint={g.odds_available ? "Com odds reais" : "Sem odds reais: só leituras"}>
            {[...g.cards, ...g.readings].length ? (
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {[...g.cards, ...g.readings].map((card) => (
                  <OpportunityCard key={card.id} card={card} />
                ))}
              </div>
            ) : (
              <EmptyState title="Nada a destacar nesta partida" />
            )}
          </Section>
        </>
      )}
      <Disclaimer />
    </>
  );
}

export default function AnalysisPage() {
  return (
    <Suspense fallback={<LoadingGrid rows={3} />}>
      <Analysis />
    </Suspense>
  );
}
