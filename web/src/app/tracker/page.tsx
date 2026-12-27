"use client";

import { CheckCheck, Trash2, X } from "lucide-react";
import { useRef, useState } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { Disclaimer, EmptyState, ErrorState, LoadingGrid, PageHeader, Section, StatTile } from "@/components/common";
import { api, type ApiError, useApi } from "@/lib/api";
import { money, num, pct, shortDate, signedPct } from "@/lib/format";
import { cn } from "@/lib/utils";

interface Group { bets: number; settled: number; wins: number; win_rate: number | null; staked: number; profit: number; roi: number | null; avg_odds: number | null; avg_expected_value: number | null }
interface Metrics {
  by_kind: Record<string, Group>;
  by_market: ({ market: string } & Group)[];
  by_odds_band: ({ band: string } & Group)[];
  by_player: ({ player: string } & Group)[];
  cumulative: { kind: string; n: number; date: string; profit: number }[];
  clv: { bets: number; average: number; no_vig: { bets: number; average: number; median_minutes: number } | null } | null;
  without_close: number;
  /** Ausente no app aberto antes desta função. */
  pinnacle?: { bets: number; games: number; average: number; ci95: [number, number] } | null;
}
interface Bet {
  id: number; game_date: string; matchup: string; kind: string; market: string; side: string; line: number | null;
  selection: string; odds: number | null; bookmaker: string | null; probability: number; expected_value: number | null;
  stake: number; status: string; result_value: number | null; profit: number | null; closing_odds: number | null; closing_minutes: number | null;
}

const KINDS = [
  ["apostado", "Apostas reais", "var(--chart-1)"],
  ["simulado", "Simuladas", "var(--chart-2)"],
  ["nao_apostado", "Não apostadas", "var(--chart-5)"],
  ["automatico", "Automáticas", "var(--chart-3)"],
  ["todos_palpites", "Todos os palpites", "var(--chart-4)"],
] as const;
const MARKETS = [["pts", "Pontos"], ["reb", "Rebotes"], ["ast", "Assistências"], ["outros", "Outros"]] as const;
const STATUS_TONE: Record<string, string> = { ganha: "text-positive", perdida: "text-negative", pendente: "text-muted-foreground", anulada: "text-grade-moderate", devolvida: "text-grade-moderate" };

/** `onPick`: o nome vira botão e a tabela rola, porque lista todos os jogadores. */
function GroupTable<K extends string>({ title, hint, rows, labelKey, picked, onPick }: {
  title: string; hint?: string; rows: (Group & Record<K, string>)[]; labelKey: K; picked?: string | null; onPick?: (label: string) => void;
}) {
  if (!rows.length) return null;
  return (
    <Section title={title} hint={hint}>
      <div className={cn("overflow-x-auto rounded-xl border border-border bg-card", onPick && "max-h-128 overflow-y-auto")}>
        <table className="tabular w-full text-sm">
          <thead className="sticky top-0 bg-card"><tr className="border-b border-border text-xs text-muted-foreground">
            {["", "Registros", "Liquidadas", "Acerto", "Lucro", "ROI", "EV médio"].map((h, i) => <th key={h + i} className={`px-3 py-2 font-medium ${i ? "text-right" : "text-left"}`}>{h}</th>)}
          </tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r[labelKey]} className={cn("border-b border-border/60 last:border-0", picked === r[labelKey] && "bg-accent")}>
                <td className="px-3 py-2">
                  {onPick ? (
                    <button onClick={() => onPick(r[labelKey])} aria-pressed={picked === r[labelKey]} className="text-left font-medium underline-offset-4 hover:text-primary hover:underline">
                      {r[labelKey]}
                    </button>
                  ) : r[labelKey]}
                </td>
                <td className="px-3 py-2 text-right">{r.bets}</td>
                <td className="px-3 py-2 text-right">{r.settled}</td>
                <td className="px-3 py-2 text-right">{pct(r.win_rate)}</td>
                <td className={cn("px-3 py-2 text-right", r.profit >= 0 ? "text-positive" : "text-negative")}>{money(r.profit)}</td>
                <td className="px-3 py-2 text-right">{signedPct(r.roi)}</td>
                <td className="px-3 py-2 text-right text-muted-foreground">{signedPct(r.avg_expected_value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

export default function TrackerPage() {
  const [kind, setKind] = useState<string>("apostado");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [markets, setMarkets] = useState<string[]>([]);
  const [player, setPlayer] = useState<string | null>(null);
  const records = useRef<HTMLDivElement>(null);
  const filters = new URLSearchParams([...(start ? [["start", start]] : []), ...(end ? [["end", end]] : []), ...markets.map((k) => ["market", k])]).toString();
  const metrics = useApi<Metrics>(`/api/bets/metrics?focus=${kind}&${filters}`);
  const bets = useApi<Bet[]>(`/api/bets?${filters}`);
  const [message, setMessage] = useState<string | null>(null);
  const reload = () => { metrics.reload(); bets.reload(); };

  const run = async (action: () => Promise<unknown>, done?: string) => {
    try { await action(); if (done) setMessage(done); reload(); } catch (e) { setMessage((e as ApiError).message); }
  };
  const settle = () => run(async () => {
    const r = await api.post<{ settled: number }>("/api/bets/settle");
    setMessage(`${r.settled} registro(s) liquidado(s) com o box score.`);
  });
  const m = metrics.data;
  const g = m?.by_kind[kind];
  const [, kindLabel, kindColor] = KINDS.find(([k]) => k === kind) ?? KINDS[0];
  const measured = kind === "apostado" || kind === "automatico" || kind === "todos_palpites"; // têm o preço da Pinnacle
  const curve = (m?.cumulative ?? []).filter((c) => c.kind === kind);
  const rows = (bets.data ?? []).filter((b) => b.kind === kind && (!player || b.selection === player));
  // API aberta antes de uma atualização ignora os filtros e devolve tudo: melhor avisar do que mostrar o recorte errado.
  const ignored = !bets.loading && !bets.error && (bets.data ?? []).some((b) =>
    (start && b.game_date < start) || (end && b.game_date > end) ||
    (markets.length > 0 && !markets.includes(MARKETS.some(([k]) => k === b.market) ? b.market : "outros")));
  const clearFilters = () => { setStart(""); setEnd(""); setMarkets([]); };
  const pickPlayer = (name: string) => { setPlayer(name); records.current?.scrollIntoView({ behavior: "smooth", block: "start" }); };
  const dateInput = "rounded-lg border border-input bg-card px-2.5 py-1 text-sm dark:scheme-dark";

  return (
    <>
      <PageHeader
        eyebrow="Bet Tracker"
        title="Histórico de palpites"
        description="Apostas reais, simuladas, não apostadas e automáticas ficam separadas. Automáticas: as indicações “Maior chance” do dia (até 10, no máximo 1 por jogador e 3 por jogo, pela chance de acerto e só acima do empate da odd, não pela nota de valor) com odd real, gravadas com 1 unidade na consulta de odds ou, se ela veio antes, quando o motor do dia termina. Todos os palpites: os demais palpites do dia com odd real (um lado por linha, o de maior chance, menos o Under com a projeção acima da linha), gravados junto e medidos à parte. A liquidação usa o box score oficial e roda na atualização diária ou neste botão."
        actions={<button onClick={settle} className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-2 text-sm hover:bg-accent"><CheckCheck className="size-4" aria-hidden /> Liquidar encerrados</button>}
      />
      {message && <p className="rounded-lg border border-border bg-card px-3 py-2 text-sm">{message}</p>}
      {(metrics.error || bets.error) && <ErrorState error={(metrics.error || bets.error)!} onRetry={reload} />}
      {metrics.loading && !m && <LoadingGrid rows={4} className="xl:grid-cols-4" />}

      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl border border-border bg-card px-4 py-3 text-sm">
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Data do jogo">
          <span className="text-muted-foreground">Data</span>
          <input type="date" aria-label="De" value={start} max={end || undefined} onChange={(e) => setStart(e.target.value)} className={dateInput} />
          <span className="text-muted-foreground">até</span>
          <input type="date" aria-label="Até" value={end} min={start || undefined} onChange={(e) => setEnd(e.target.value)} className={dateInput} />
        </div>
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Tipo de aposta">
          <span className="mr-1 text-muted-foreground">Tipo de aposta</span>
          {MARKETS.map(([key, label]) => {
            const on = markets.includes(key);
            return (
              <button key={key} aria-pressed={on} title={key === "outros" ? "Vencedor, handicap, total e os demais mercados" : undefined}
                onClick={() => setMarkets(on ? markets.filter((k) => k !== key) : [...markets, key])}
                className={cn("rounded-full border px-3 py-1 text-xs", on ? "border-primary bg-primary/15 text-primary" : "border-border text-muted-foreground hover:text-foreground")}>
                {label}
              </button>
            );
          })}
        </div>
        {filters && <button onClick={clearFilters} className="text-xs text-muted-foreground underline underline-offset-4 hover:text-foreground">Limpar filtros</button>}
        {m && (metrics.loading || bets.loading) && <span role="status" className="text-xs text-muted-foreground">Atualizando…</span>}
      </div>
      {ignored && (
        <p role="alert" className="rounded-xl border border-negative/40 bg-negative/10 px-4 py-3 text-sm">
          Os filtros não foram aplicados: os números abaixo são de todas as datas e tipos. O app aberto é de antes desta função; feche e abra de novo.
        </p>
      )}

      <div className="flex flex-wrap rounded-lg border border-border bg-card p-0.5 text-sm w-fit" role="radiogroup" aria-label="Tipo de registro">
        {KINDS.map(([k, label]) => (
          <button key={k} role="radio" aria-checked={kind === k} onClick={() => setKind(k)} className={cn("rounded-md px-3 py-1", kind === k ? "bg-accent font-medium" : "text-muted-foreground")}>
            {label} <span className="tabular text-xs text-muted-foreground">{m?.by_kind[k]?.bets ?? 0}</span>
          </button>
        ))}
      </div>

      {m && (
        g ? (
          <div className={cn("grid gap-3 sm:grid-cols-2", measured ? "xl:grid-cols-3" : "xl:grid-cols-5")}>
            <StatTile label="Lucro (unidades)" value={money(g.profit)} tone={g.profit >= 0 ? "positive" : "negative"} detail={`${money(g.staked)} apostadas`} />
            <StatTile label="ROI / Yield" value={signedPct(g.roi)} detail="lucro ÷ total apostado" tone={g.roi == null ? "muted" : g.roi >= 0 ? "positive" : "negative"} />
            <StatTile label="Taxa de acerto" value={pct(g.win_rate)} detail={`${g.wins}/${g.settled} liquidadas`} />
            <StatTile label="EV médio na entrada" value={signedPct(g.avg_expected_value)} detail={`odd média ${num(g.avg_odds, 2)}`} />
            {m.clv?.no_vig ? (
              <StatTile label="CLV sem margem" value={signedPct(m.clv.no_vig.average)} tone={m.clv.no_vig.average >= 0 ? "positive" : "negative"} detail={`${m.clv.no_vig.bets} apostas, odd de ${num(m.clv.no_vig.median_minutes, 0)} min antes do jogo; ${m.without_close} sem cotação na última hora`} />
            ) : (
              <StatTile label="CLV" value={m.clv ? signedPct(m.clv.average) : "—"} detail={m.clv ? `${m.clv.bets} com odd de fechamento, com a margem da casa` : m.without_close ? `${m.without_close} apostas sem cotação na última hora antes do jogo` : "nenhuma aposta encerrada"} />
            )}
            {measured && (
              <StatTile
                label="Contra o preço final da Pinnacle"
                value={m.pinnacle ? signedPct(m.pinnacle.average) : "—"}
                tone={!m.pinnacle ? "muted" : m.pinnacle.ci95[0] > 0 ? "positive" : m.pinnacle.ci95[1] < 0 ? "negative" : "default"}
                detail={m.pinnacle ? `retorno esperado; margem de erro de ${signedPct(m.pinnacle.ci95[0])} a ${signedPct(m.pinnacle.ci95[1])}, ${m.pinnacle.bets} ${kind === "apostado" ? "apostas" : "palpites"} em ${m.pinnacle.games} jogos` : "chega no dia seguinte aos jogos"}
              />
            )}
          </div>
        ) : (
          <EmptyState title={`Nenhum registro em “${kindLabel}”${filters ? " com esses filtros" : ""}`}>
            {filters ? "Mude a data ou o tipo de aposta." : "Registre palpites pelos cards de Betting Intelligence."}
          </EmptyState>
        )
      )}

      {g && (
        <Section title={`Lucro acumulado · ${kindLabel}`} hint="em unidades, por número de apostas liquidadas">
          {curve.length > 0 ? (
            <>
              <div className="h-64 rounded-xl border border-border bg-card p-3">
                <ResponsiveContainer>
                  <LineChart data={curve} margin={{ top: 8, right: 12, bottom: 0, left: -10 }}>
                    <CartesianGrid stroke="var(--border)" />
                    <XAxis type="number" dataKey="n" allowDecimals={false} tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} />
                    <YAxis tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} />
                    <Tooltip contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 }} formatter={(v) => money(Number(v))} labelFormatter={(n) => `Aposta ${n}`} />
                    {/* Um ponto só não forma linha: sem a bolinha o gráfico pareceria vazio. */}
                    <Line dataKey="profit" name={kindLabel} stroke={kindColor} strokeWidth={2} dot={curve.length === 1} isAnimationActive={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
              <p className="text-xs text-muted-foreground">Com poucas dezenas de apostas, a variação é dominada pela sorte. Compare o lucro com o EV médio na entrada e com o CLV.</p>
            </>
          ) : (
            <EmptyState title={`Nenhuma aposta liquidada em “${kindLabel}”${filters ? " com esses filtros" : ""}`} />
          )}
        </Section>
      )}

      {m && (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
          <GroupTable title={`Por mercado · ${kindLabel}`} rows={m.by_market} labelKey="market" />
          <GroupTable title={`Por faixa de odd · ${kindLabel}`} rows={m.by_odds_band} labelKey="band" />
        </div>
      )}
      {m && <GroupTable title={`Por jogador · ${kindLabel}`} hint="clique no nome para ver só as apostas desse jogador" rows={m.by_player} labelKey="player" picked={player} onPick={pickPlayer} />}

      <div ref={records} className="scroll-mt-20">
      <Section title={`Registros: ${kindLabel}${player ? ` · ${player}` : ""}`}>
        {player && (
          <button onClick={() => setPlayer(null)} className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-sm hover:bg-accent">
            <X className="size-3.5" aria-hidden /> Ver todos os jogadores
          </button>
        )}
        {bets.loading && !bets.data && <LoadingGrid rows={1} />}
        {player && bets.data && !rows.length && <EmptyState title={`Nenhum registro de ${player} em “${kindLabel}”`} />}
        {rows.length > 0 && (
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <table className="tabular w-full text-sm">
              <thead><tr className="border-b border-border text-xs text-muted-foreground">
                {["Data", "Seleção", "Odd", "Prob.", "EV", "Unid.", "Status", "Lucro", "Fechamento", ""].map((h, i) => <th key={h + i} className={`px-3 py-2 font-medium ${i > 1 ? "text-right" : "text-left"}`}>{h}</th>)}
              </tr></thead>
              <tbody>
                {rows.map((b) => (
                  <tr key={b.id} className="border-b border-border/60 last:border-0">
                    <td className="px-3 py-2 text-muted-foreground">{shortDate(b.game_date)}</td>
                    <td className="px-3 py-2">
                      <span className="font-medium">{b.selection}</span>{" "}
                      <span className="text-xs text-muted-foreground">{b.market} {b.side} {b.line ?? ""} · {b.matchup}</span>
                    </td>
                    <td className="px-3 py-2 text-right">{b.odds ? num(b.odds, 2) : <span className="text-xs text-grade-moderate">sem odd</span>}</td>
                    <td className="px-3 py-2 text-right">{pct(b.probability)}</td>
                    <td className="px-3 py-2 text-right">{signedPct(b.expected_value)}</td>
                    <td className="px-3 py-2 text-right">{num(b.stake, 2)}</td>
                    <td className={cn("px-3 py-2 text-right capitalize", STATUS_TONE[b.status])}>{b.status}{b.result_value != null ? ` (${num(b.result_value, 0)})` : ""}</td>
                    <td className={cn("px-3 py-2 text-right", (b.profit ?? 0) >= 0 ? "text-positive" : "text-negative")}>{b.profit != null ? money(b.profit) : "—"}</td>
                    <td className="px-3 py-2 text-right">
                      <input
                        defaultValue={b.closing_odds ?? ""}
                        inputMode="decimal"
                        aria-label={`Odd de fechamento de ${b.selection}`}
                        title={b.closing_minutes != null ? `Última cotação consultada, ${b.closing_minutes} min antes do jogo` : undefined}
                        placeholder="—"
                        className="w-16 rounded border border-input bg-background px-1.5 py-0.5 text-right text-xs"
                        onBlur={(e) => {
                          const value = Number(e.target.value.replace(",", "."));
                          if (e.target.value && value > 1 && value !== b.closing_odds) run(() => api.patch(`/api/bets/${b.id}`, { closing_odds: value }), "Odd de fechamento salva.");
                        }}
                      />
                    </td>
                    <td className="px-3 py-2 text-right">
                      <button onClick={() => run(() => api.delete(`/api/bets/${b.id}`), "Registro removido.")} aria-label={`Remover ${b.selection}`} className="rounded p-1 text-muted-foreground hover:bg-accent hover:text-negative">
                        <Trash2 className="size-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      </div>
      <Disclaimer />
    </>
  );
}
