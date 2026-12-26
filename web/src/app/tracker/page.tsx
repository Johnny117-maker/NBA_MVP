"use client";

import { CheckCheck, Trash2 } from "lucide-react";
import { useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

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
const STATUS_TONE: Record<string, string> = { ganha: "text-positive", perdida: "text-negative", pendente: "text-muted-foreground", anulada: "text-grade-moderate", devolvida: "text-grade-moderate" };

function GroupTable<K extends string>({ title, rows, labelKey }: { title: string; rows: (Group & Record<K, string>)[]; labelKey: K }) {
  if (!rows.length) return null;
  return (
    <Section title={title}>
      <div className="overflow-x-auto rounded-xl border border-border bg-card">
        <table className="tabular w-full text-sm">
          <thead><tr className="border-b border-border text-xs text-muted-foreground">
            {["", "Registros", "Liquidadas", "Acerto", "Lucro", "ROI", "EV médio"].map((h, i) => <th key={h + i} className={`px-3 py-2 font-medium ${i ? "text-right" : "text-left"}`}>{h}</th>)}
          </tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r[labelKey]} className="border-b border-border/60 last:border-0">
                <td className="px-3 py-2">{r[labelKey]}</td>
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
  const metrics = useApi<Metrics>(`/api/bets/metrics?focus=${kind}`);
  const bets = useApi<Bet[]>("/api/bets");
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
  const kindLabel = KINDS.find(([k]) => k === kind)?.[1];
  const rows = (bets.data ?? []).filter((b) => b.kind === kind);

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

      <div className="flex rounded-lg border border-border bg-card p-0.5 text-sm w-fit" role="radiogroup" aria-label="Tipo de registro">
        {KINDS.map(([k, label]) => (
          <button key={k} role="radio" aria-checked={kind === k} onClick={() => setKind(k)} className={cn("rounded-md px-3 py-1", kind === k ? "bg-accent font-medium" : "text-muted-foreground")}>
            {label} <span className="tabular text-xs text-muted-foreground">{m?.by_kind[k]?.bets ?? 0}</span>
          </button>
        ))}
      </div>

      {m && (
        g ? (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
            <StatTile label="Lucro (unidades)" value={money(g.profit)} tone={g.profit >= 0 ? "positive" : "negative"} detail={`${money(g.staked)} apostadas`} />
            <StatTile label="ROI / Yield" value={signedPct(g.roi)} detail="lucro ÷ total apostado" tone={g.roi == null ? "muted" : g.roi >= 0 ? "positive" : "negative"} />
            <StatTile label="Taxa de acerto" value={pct(g.win_rate)} detail={`${g.wins}/${g.settled} liquidadas`} />
            <StatTile label="EV médio na entrada" value={signedPct(g.avg_expected_value)} detail={`odd média ${num(g.avg_odds, 2)}`} />
            {m.clv?.no_vig ? (
              <StatTile label="CLV sem margem" value={signedPct(m.clv.no_vig.average)} tone={m.clv.no_vig.average >= 0 ? "positive" : "negative"} detail={`${m.clv.no_vig.bets} apostas, odd de ${num(m.clv.no_vig.median_minutes, 0)} min antes do jogo; ${m.without_close} sem cotação na última hora`} />
            ) : (
              <StatTile label="CLV" value={m.clv ? signedPct(m.clv.average) : "—"} detail={m.clv ? `${m.clv.bets} com odd de fechamento, com a margem da casa` : m.without_close ? `${m.without_close} apostas sem cotação na última hora antes do jogo` : "nenhuma aposta encerrada"} />
            )}
          </div>
        ) : (
          <EmptyState title={`Nenhum registro em “${kindLabel}”`}>Registre palpites pelos cards de Betting Intelligence.</EmptyState>
        )
      )}

      {m && m.cumulative.length > 0 && (
        <Section title="Lucro acumulado" hint="em unidades, por número de apostas liquidadas">
          <div className="h-64 rounded-xl border border-border bg-card p-3">
            <ResponsiveContainer>
              <LineChart margin={{ top: 8, right: 12, bottom: 0, left: -10 }}>
                <CartesianGrid stroke="var(--border)" />
                <XAxis type="number" dataKey="n" allowDecimals={false} tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} />
                <YAxis tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} />
                <Tooltip contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 }} formatter={(v) => money(Number(v))} labelFormatter={(n) => `Aposta ${n}`} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                {KINDS.map(([k, label, color]) => {
                  const data = m.cumulative.filter((c) => c.kind === k);
                  return data.length ? <Line key={k} data={data} dataKey="profit" name={label} stroke={color} strokeWidth={2} dot={false} isAnimationActive={false} /> : null;
                })}
              </LineChart>
            </ResponsiveContainer>
          </div>
          <p className="text-xs text-muted-foreground">Com poucas dezenas de apostas, a variação é dominada pela sorte. Compare o lucro com o EV médio na entrada e com o CLV.</p>
        </Section>
      )}

      {m && (
        <div className="grid gap-6 xl:grid-cols-2">
          <GroupTable title={`Por mercado · ${kindLabel}`} rows={m.by_market} labelKey="market" />
          <GroupTable title={`Por faixa de odd · ${kindLabel}`} rows={m.by_odds_band} labelKey="band" />
        </div>
      )}
      {m && <GroupTable title={`Por jogador · ${kindLabel}`} rows={m.by_player.slice(0, 15)} labelKey="player" />}

      <Section title={`Registros: ${kindLabel}`}>
        {bets.loading && !bets.data && <LoadingGrid rows={1} />}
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
      <Disclaimer />
    </>
  );
}
