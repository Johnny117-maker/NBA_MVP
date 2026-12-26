"use client";

import { AlertTriangle, ArrowRightLeft, RefreshCw, TrendingUp } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import {
  DataStatusBar,
  Disclaimer,
  EmptyState,
  ErrorState,
  LoadingGrid,
  matchesName,
  PageHeader,
  PlayerSearch,
  Section,
} from "@/components/common";
import { GRADE_ORDER, GRADE_STYLE } from "@/components/grade";
import { OpportunityCard } from "@/components/opportunity-card";
import { api, type ApiError, type Board, type Card, type Grade, useApi } from "@/lib/api";
import { num, signedPct, tipoff } from "@/lib/format";
import { cn } from "@/lib/utils";

const VALUE_GRADES: Grade[] = ["Excelente oportunidade", "Boa oportunidade", "Oportunidade moderada"];

function CardGrid({ cards }: { cards: Card[] }) {
  return (
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {cards.map((card) => (
        <OpportunityCard key={card.id} card={card} />
      ))}
    </div>
  );
}

export default function BettingPage() {
  const board = useApi<Board>("/api/board");
  const [market, setMarket] = useState("todos");
  const [query, setQuery] = useState("");
  // "top" = indicações do dia (maior chance de acerto); as notas filtram só por valor.
  const [view, setView] = useState<"top" | Grade>("top");
  const [refreshing, setRefreshing] = useState(false);
  const [refreshMessage, setRefreshMessage] = useState<string | null>(null);

  const data = board.data;
  const markets = useMemo(() => {
    const all = [...(data?.cards ?? []), ...(data?.readings ?? [])];
    return Array.from(new Map(all.map((c) => [c.market, c.market_label])).entries());
  }, [data]);

  const rank = (grade: Grade) => GRADE_ORDER.indexOf(grade);
  // Com busca ativa, só ficam os cards de jogador cujo nome bate.
  const byName = (c: Card) => !query.trim() || (c.bet_type === "player" && matchesName(c.selection, query));
  const filtered = (data?.cards ?? []).filter(
    (c) => (view === "top" ? c.top_pick : rank(c.grade) <= rank(view)) && (market === "todos" || c.market === market) && byName(c),
  );
  const valueCards = view === "top" ? filtered : filtered.filter((c) => VALUE_GRADES.includes(c.grade));
  const valueHint = view === "top" ? "indicações" : "com valor";
  const playerCards = valueCards.filter((c) => c.bet_type === "player");
  const gameCards = valueCards.filter((c) => c.bet_type === "game");
  const avoidCards = (data?.cards ?? []).filter((c) => c.grade === "Evitar aposta" && !c.top_pick && byName(c)).slice(0, 6);
  const readings = (data?.readings ?? []).filter((c) => (market === "todos" || c.market === market) && byName(c));
  const potentialGames = [...(data?.games ?? [])]
    .filter((g) => g.open_for_bets)
    .sort((a, b) => b.opportunities - a.opportunities || (b.best_expected_value ?? -1) - (a.best_expected_value ?? -1));
  const gamesWithoutProps = potentialGames.filter(
    (g) => !data?.cards.some((c) => c.game_key === g.game_key && c.bet_type === "player"),
  );
  const avoidGames = (data?.games ?? []).filter((g) => g.avoid_reasons.length > 0);
  const players = Array.from(
    valueCards
      .filter((c) => c.bet_type === "player")
      .reduce((map, c) => map.set(c.selection, [...(map.get(c.selection) ?? []), c]), new Map<string, Card[]>()),
  );

  const refreshOdds = async () => {
    setRefreshing(true);
    setRefreshMessage(null);
    try {
      const result = await api.post<{ quotes: number; errors: string[] }>("/api/odds/refresh");
      setRefreshMessage(
        `${result.quotes} cotações recebidas.` + (result.errors.length ? ` Avisos: ${result.errors.join("; ")}` : ""),
      );
      board.reload();
    } catch (err) {
      setRefreshMessage((err as ApiError).message);
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Betting Intelligence"
        title="Indicações do dia"
        description="“Maior chance” são as indicações do dia: até 10 palpites com a maior chance de acerto, sempre acima do que a odd exige para empatar, no máximo 1 por jogador e 3 por jogo. As notas de valor (Excelente, Boa, Moderada) medem só o EV e servem como filtro alternativo."
        actions={
          <button
            onClick={refreshOdds}
            disabled={refreshing}
            className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-2 text-sm hover:bg-accent disabled:opacity-60"
          >
            <RefreshCw className={cn("size-4", refreshing && "animate-spin")} aria-hidden />
            Consultar odds
          </button>
        }
      />
      {refreshMessage && <p className="rounded-lg border border-border bg-card px-3 py-2 text-sm">{refreshMessage}</p>}
      {board.error && <ErrorState error={board.error} onRetry={board.reload} />}
      {board.loading && !data && <LoadingGrid rows={6} />}
      {data && (
        <>
          <DataStatusBar status={data.data_status} />

          <div className="flex flex-wrap items-center gap-3">
            <PlayerSearch value={query} onChange={setQuery} />
            <label className="text-sm">
              <span className="sr-only">Mercado</span>
              <select
                value={market}
                onChange={(e) => setMarket(e.target.value)}
                className="rounded-lg border border-input bg-card px-3 py-1.5 text-sm"
              >
                <option value="todos">Todos os mercados</option>
                {markets.map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <div className="flex rounded-lg border border-border bg-card p-0.5 text-xs" role="radiogroup" aria-label="Visão">
              <button
                role="radio"
                aria-checked={view === "top"}
                onClick={() => setView("top")}
                className={cn("rounded-md px-3 py-1", view === "top" ? "bg-accent font-medium" : "text-muted-foreground")}
              >
                Maior chance
              </button>
              {VALUE_GRADES.map((grade) => (
                <button
                  key={grade}
                  role="radio"
                  aria-checked={view === grade}
                  onClick={() => setView(grade)}
                  title={`Valor mínimo: ${grade}`}
                  className={cn("rounded-md px-3 py-1", view === grade ? "bg-accent font-medium" : "text-muted-foreground")}
                >
                  Valor {GRADE_STYLE[grade].short}+
                </button>
              ))}
            </div>
          </div>

          {!data.data_status.odds_available && (
            <div className="flex gap-3 rounded-xl border border-grade-moderate/40 bg-grade-moderate/10 px-4 py-3 text-sm">
              <AlertTriangle className="mt-0.5 size-4 shrink-0 text-grade-moderate" aria-hidden />
              <div>
                <p className="font-medium">Odds reais indisponíveis</p>
                <p className="text-muted-foreground">
                  Sem cotação de casa, a plataforma não calcula EV nem edge e não aponta oportunidades. Configure
                  NBA_ODDS_API_KEY e use “Consultar odds”. Abaixo ficam só leituras estatísticas.
                </p>
              </div>
            </div>
          )}

          {data.data_status.odds_available && gamesWithoutProps.length > 0 && (
            <p className="flex items-center gap-2 rounded-lg border border-grade-moderate/40 bg-grade-moderate/10 px-3 py-2 text-sm">
              <AlertTriangle className="size-4 shrink-0 text-grade-moderate" aria-hidden />
              Sem odds de jogador em {gamesWithoutProps.map((g) => `${g.away} @ ${g.home}`).join(", ")}: a consulta falhou, a casa ainda não abriu ou o limite de créditos do dia acabou.
            </p>
          )}

          <Section title="Estatísticas de jogadores" hint={`${playerCards.length} ${valueHint}`}>
            {playerCards.length ? (
              <CardGrid cards={playerCards} />
            ) : (
              <EmptyState title={`Nenhuma prop ${view === "top" ? "indicada" : "com valor"} ${query.trim() ? `para “${query.trim()}”` : "no filtro atual"}`}>
                {query.trim()
                  ? "Veja as leituras estatísticas e as cotações para evitar mais abaixo."
                  : !data.data_status.odds_available
                  ? "Sem odds reais não há como montar indicações nem medir valor."
                  : view === "top" && !data.data_status.engine_ready
                  ? "O motor de hoje ainda está calculando. As indicações aparecem quando ele terminar: atualize a página em alguns minutos."
                  : view === "top"
                  ? "Ficam de fora das indicações: chance abaixo do empate da odd, jogador em dúvida ou sem boletim de lesões válido e odd consultada há mais de 2 h. “Consultar odds” atualiza as cotações."
                  : "As cotações de hoje não superam o erro do modelo. É o resultado mais comum, e o correto."
}
              </EmptyState>
            )}
          </Section>

          {gameCards.length > 0 && (
            <Section title="Resultados de partidas" hint="Moneyline, handicap e total">
              <CardGrid cards={gameCards} />
            </Section>
          )}

          <div className="grid gap-6 lg:grid-cols-2">
            <Section title="Jogos com maior potencial">
              <ul className="divide-y divide-border rounded-xl border border-border bg-card">
                {potentialGames.length === 0 && <li className="px-4 py-3 text-sm text-muted-foreground">Nenhum jogo aberto.</li>}
                {potentialGames.map((game) => (
                  <li key={game.game_key}>
                    <Link href={`/analise?game=${encodeURIComponent(game.game_key)}`} className="flex items-center justify-between px-4 py-3 hover:bg-accent/40">
                      <span>
                        <span className="font-medium">
                          {game.away} @ {game.home}
                        </span>
                        <span className="block text-xs text-muted-foreground">{tipoff(game.tipoff)}</span>
                      </span>
                      <span className="tabular text-right text-xs">
                        <span className="block">{game.opportunities} com valor</span>
                        <span className="text-muted-foreground">
                          {game.best_expected_value != null ? `melhor EV ${signedPct(game.best_expected_value)}` : game.projection ? `total proj. ${num(game.projection.total, 0)}` : "sem projeção"}
                        </span>
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            </Section>
            <Section title="Partidas a evitar">
              {avoidGames.length ? (
                <ul className="space-y-2">
                  {avoidGames.map((game) => (
                    <li key={game.game_key} className="rounded-xl border border-grade-avoid/30 bg-grade-avoid/5 px-4 py-3 text-sm">
                      <p className="font-medium">
                        {game.away} @ {game.home}
                      </p>
                      <ul className="text-xs text-muted-foreground">
                        {game.avoid_reasons.map((r) => (
                          <li key={r}>· {r}</li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rounded-xl border border-border bg-card px-4 py-3 text-sm text-muted-foreground">
                  Nenhuma partida com problema de dados ou de disponibilidade hoje.
                </p>
              )}
            </Section>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <Section title="Alertas de mudança de linha">
              {data.line_alerts.length ? (
                <ul className="space-y-2 text-sm">
                  {data.line_alerts.map((alert, i) => (
                    <li key={i} className="flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-2">
                      <ArrowRightLeft className="size-4 text-grade-moderate" aria-hidden /> {alert.selection}
                      <span className="text-xs text-muted-foreground">
                        {String(alert.detail.first_line ?? "")} → {String(alert.detail.last_line ?? "")} · odd {String(alert.detail.first_odds)} → {String(alert.detail.last_odds)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rounded-xl border border-border bg-card px-4 py-3 text-sm text-muted-foreground">
                  {data.data_status.odds_available ? "Sem mudanças desde a primeira consulta." : "Precisa de ao menos duas consultas de odds."}
                </p>
              )}
            </Section>
            <Section title="Jogadores em destaque">
              {players.length ? (
                <ul className="space-y-2">
                  {players.map(([name, cards]) => (
                    <li key={name} className="flex items-center justify-between rounded-lg border border-border bg-card px-3 py-2 text-sm">
                      <Link href={`/props?player=${cards[0].player_id}`} className="font-medium hover:underline">
                        {name}
                      </Link>
                      <span className="text-xs text-muted-foreground">
                        {cards.map((c) => `${c.market_label} ${c.side} ${num(c.line)}`).join(" · ")}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rounded-xl border border-border bg-card px-4 py-3 text-sm text-muted-foreground">{view === "top" ? "Nenhum jogador entre as indicações de hoje." : "Nenhum jogador com prop de valor hoje."}</p>
              )}
            </Section>
          </div>

          {avoidCards.length > 0 && (
            <Section title="Cotações para evitar" hint="EV negativo, jogador fora ou amostra insuficiente">
              <CardGrid cards={avoidCards} />
            </Section>
          )}

          <Section
            title="Leituras estatísticas (sem odd)"
            hint={`Probabilidade calibrada ≥ ${Math.round(data.data_status.min_reading_probability * 100)}% contra a linha de referência`}
          >
            <p className="flex items-center gap-2 text-xs text-muted-foreground">
              <TrendingUp className="size-3.5" aria-hidden /> Não são palpites: mostram onde a projeção se afasta da média do
              jogador. Sem odd real, não há como saber se existe valor.
            </p>
            {readings.length ? <CardGrid cards={readings} /> : <EmptyState title="Nenhuma leitura passou do limiar hoje" />}
          </Section>
          <Disclaimer />
        </>
      )}
    </>
  );
}
