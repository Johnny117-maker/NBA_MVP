"use client";

import Link from "next/link";

import { DataStatusBar, Disclaimer, ErrorState, LoadingGrid, PageHeader, Section, StatTile } from "@/components/common";
import { GRADE_ORDER, GRADE_STYLE } from "@/components/grade";
import { OpportunityCard } from "@/components/opportunity-card";
import { useApi, type Card, type DataStatus, type Grade } from "@/lib/api";
import { pct, signedPct, tipoff } from "@/lib/format";
import { cn } from "@/lib/utils";

interface Overview {
  day: string;
  games: number;
  open_games: number;
  grade_counts: Record<Grade, number>;
  top_opportunities: Card[];
  readings: number;
  line_alerts: number;
  data: DataStatus;
  tracker: Record<string, { bets: number; settled: number; roi: number | null; win_rate: number | null; profit: number }>;
}

interface GameLite {
  game_key: string;
  home: string;
  away: string;
  tipoff: string | null;
  state: string;
  projection: { home_win_probability: number; total: number } | null;
  opportunities: number;
}

export default function OverviewPage() {
  const overview = useApi<Overview>("/api/overview");
  const games = useApi<GameLite[]>("/api/games");
  const data = overview.data;
  const totalPriced = data ? Object.values(data.grade_counts).reduce((a, b) => a + b, 0) : 0;
  const realBets = data?.tracker?.apostado;

  return (
    <>
      <PageHeader
        eyebrow="Overview"
        title="Rodada de hoje"
        description="O que vale a atenção hoje, com a origem de cada dado à vista."
      />
      {overview.error && <ErrorState error={overview.error} onRetry={overview.reload} />}
      {overview.loading && !data && <LoadingGrid rows={4} className="xl:grid-cols-4" />}
      {data && (
        <>
          <DataStatusBar status={data.data} />
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile label="Jogos hoje" value={data.games} detail={`${data.open_games} ainda sem começar`} />
            <StatTile
              label="Oportunidades com valor"
              value={(data.grade_counts["Excelente oportunidade"] ?? 0) + (data.grade_counts["Boa oportunidade"] ?? 0) + (data.grade_counts["Oportunidade moderada"] ?? 0)}
              detail={data.data.odds_available ? `de ${totalPriced} cotações analisadas` : "Sem odds reais hoje"}
              tone={data.data.odds_available ? "default" : "muted"}
            />
            <StatTile label="Alertas de linha" value={data.line_alerts} detail="Linhas ou odds que mudaram" />
            <StatTile
              label="ROI das apostas reais"
              value={realBets?.roi != null ? signedPct(realBets.roi) : "—"}
              detail={realBets ? `${realBets.settled} liquidadas` : "Nenhuma aposta registrada"}
              tone={realBets?.roi == null ? "muted" : realBets.roi >= 0 ? "positive" : "negative"}
            />
          </div>

          {totalPriced > 0 && (
            <Section title="Distribuição das cotações analisadas">
              <div className="flex h-3 overflow-hidden rounded-full bg-muted">
                {GRADE_ORDER.map((grade) => (
                  <div
                    key={grade}
                    className={GRADE_STYLE[grade].dot}
                    style={{ width: `${((data.grade_counts[grade] ?? 0) / totalPriced) * 100}%` }}
                    title={`${grade}: ${data.grade_counts[grade] ?? 0}`}
                  />
                ))}
              </div>
              <div className="flex flex-wrap gap-4 text-xs text-muted-foreground">
                {GRADE_ORDER.map((grade) => (
                  <span key={grade} className="inline-flex items-center gap-1.5">
                    <span className={cn("size-2 rounded-full", GRADE_STYLE[grade].dot)} /> {GRADE_STYLE[grade].short}{" "}
                    <strong className="tabular text-foreground">{data.grade_counts[grade] ?? 0}</strong>
                  </span>
                ))}
              </div>
            </Section>
          )}

          <Section title="Indicações do dia · Maior chance" hint="As 3 primeiras, por chance de acerto e acima do empate da odd; a nota de valor e o EV do modelo são só informativos">
            {data.top_opportunities.length ? (
              <div className="grid gap-3 lg:grid-cols-3">
                {data.top_opportunities.map((card) => (
                  <OpportunityCard key={card.id} card={card} compact />
                ))}
              </div>
            ) : (
              <p className="rounded-xl border border-border bg-card px-4 py-3 text-sm text-muted-foreground">
                {data.data.odds_available && !data.data.engine_ready
                  ? "O motor de hoje ainda está calculando. As indicações aparecem quando ele terminar: atualize a página em alguns minutos."
                  : data.data.odds_available
                  ? "Nenhum palpite entrou nas indicações: ficam de fora chance abaixo do empate da odd, jogador em dúvida ou sem boletim de lesões válido e odd consultada há mais de 2 h."
                  : "Sem odds reais, a plataforma não monta indicações. Veja as leituras estatísticas em "}
                {!data.data.odds_available && (
                  <Link href="/betting" className="text-primary hover:underline">
                    Betting Intelligence
                  </Link>
                )}
              </p>
            )}
            {data.top_opportunities.length > 0 && (
              <Link href="/betting" className="text-sm text-primary hover:underline">
                Ver todas as indicações do dia
              </Link>
            )}
          </Section>
        </>
      )}

      <Section title="Agenda">
        {games.data && games.data.length === 0 && <p className="text-sm text-muted-foreground">Sem jogos registrados para hoje.</p>}
        <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
          {games.data?.map((game) => (
            <Link
              key={game.game_key}
              href={`/analise?game=${encodeURIComponent(game.game_key)}`}
              className="flex items-center justify-between rounded-xl border border-border bg-card px-4 py-3 hover:border-foreground/20"
            >
              <div>
                <p className="font-medium">
                  {game.away} <span className="text-muted-foreground">@</span> {game.home}
                </p>
                <p className="text-xs text-muted-foreground">{tipoff(game.tipoff)}</p>
              </div>
              {game.projection && (
                <div className="tabular text-right text-xs">
                  <p>
                    {game.home} <strong>{pct(game.projection.home_win_probability, 0)}</strong>
                  </p>
                  <p className="text-muted-foreground">total {Math.round(game.projection.total)}</p>
                </div>
              )}
            </Link>
          ))}
        </div>
      </Section>
      <Disclaimer />
    </>
  );
}
