"use client";

import { BedDouble, HeartPulse } from "lucide-react";
import Link from "next/link";

import { FormDots } from "@/components/charts";
import { Disclaimer, EmptyState, ErrorState, LoadingGrid, PageHeader } from "@/components/common";
import { type GameRow, useApi } from "@/lib/api";
import { num, pct, tipoff } from "@/lib/format";

function TeamLine({ code, brief, probability, points, rest }: { code: string; brief: GameRow["home_team"]; probability?: number; points?: number; rest: number | null | undefined }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <div className="min-w-0">
        <p className="flex items-center gap-2 font-semibold">
          {code}
          {brief && <span className="tabular text-xs font-normal text-muted-foreground">{brief.record}</span>}
          {rest === 1 && (
            <span className="inline-flex items-center gap-1 rounded bg-grade-moderate/15 px-1.5 text-[10px] font-medium text-grade-moderate">
              <BedDouble className="size-3" aria-hidden /> B2B
            </span>
          )}
        </p>
        {brief && (
          <p className="flex items-center gap-2 text-xs text-muted-foreground">
            <FormDots form={brief.form} /> Net {num(brief.net)} · Pace {num(brief.pace, 0)}
          </p>
        )}
      </div>
      <div className="tabular text-right">
        {points !== undefined && <p className="text-lg font-semibold">{Math.round(points)}</p>}
        {probability !== undefined && <p className="text-xs text-muted-foreground">{pct(probability, 0)}</p>}
      </div>
    </div>
  );
}

export default function GamesPage() {
  const games = useApi<GameRow[]>("/api/games");
  return (
    <>
      <PageHeader eyebrow="Jogos do Dia" title="Calendário e confrontos" description="Probabilidade de vitória e placar projetado pelo modelo de times (Elo + Ridge), com contexto de descanso e lesões." />
      {games.error && <ErrorState error={games.error} onRetry={games.reload} />}
      {games.loading && !games.data && <LoadingGrid rows={6} />}
      {games.data?.length === 0 && (
        <EmptyState title="Sem jogos registrados para hoje">A agenda é atualizada pela sincronização diária (Streamlit ou scripts/update_daily.py).</EmptyState>
      )}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {games.data?.map((game) => {
          const p = game.projection;
          const unconfirmed = game.injuries.filter((i) => i.status !== "Fora").length;
          const out = game.injuries.length - unconfirmed;
          return (
            <Link
              key={game.game_key}
              href={`/analise?game=${encodeURIComponent(game.game_key)}`}
              className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4 hover:border-foreground/20"
            >
              <div className="flex items-center justify-between text-xs text-muted-foreground">
                <span>{tipoff(game.tipoff)}</span>
                <span className="uppercase">{game.state === "pre" ? "Pré-jogo" : game.state === "live" ? "Ao vivo" : "Encerrado"}</span>
              </div>
              <TeamLine code={game.away} brief={game.away_team} probability={p?.away_win_probability} points={p?.away_points} rest={game.rest[game.away]} />
              <TeamLine code={game.home} brief={game.home_team} probability={p?.home_win_probability} points={p?.home_points} rest={game.rest[game.home]} />
              {p && (
                <div className="flex h-1.5 overflow-hidden rounded-full bg-muted" aria-label={`${game.home} ${pct(p.home_win_probability, 0)}`}>
                  <div className="bg-chart-5" style={{ width: `${p.away_win_probability * 100}%` }} />
                  <div className="bg-primary" style={{ width: `${p.home_win_probability * 100}%` }} />
                </div>
              )}
              <div className="flex items-center justify-between text-xs text-muted-foreground">
                <span className="inline-flex items-center gap-1">
                  <HeartPulse className="size-3.5" aria-hidden /> {out} fora · {unconfirmed} sem confirmação
                </span>
                <span>{p ? `Total proj. ${num(p.total, 0)} · confiança ${p.confidence.toLowerCase()}` : "Sem projeção"}</span>
              </div>
            </Link>
          );
        })}
      </div>
      <Disclaimer />
    </>
  );
}
