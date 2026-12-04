"use client";

import { CartesianGrid, Line, ReferenceLine, ResponsiveContainer, Scatter, ComposedChart, Tooltip, XAxis, YAxis } from "recharts";

import { Disclaimer, ErrorState, LoadingGrid, PageHeader, Section, StatTile } from "@/components/common";
import { MlCenter } from "@/components/ml-center";
import { useApi } from "@/lib/api";
import { num, pct, shortDate } from "@/lib/format";

interface Score {
  n: number; brier: number; brier_reference: number; log_loss: number; over_rate: number; mean_probability: number;
  calibration: { bin_low: number; bin_high: number; predicted: number; observed: number; n: number }[];
}
interface Performance {
  props: { available: boolean; start?: string; end?: string; overall?: Score; by_market?: Record<string, Score>; method?: string };
  prop_calibration: { intercept: number; slope: number; n: number; start: string; end: string } | null;
  team: { accuracy?: number; log_loss?: number; brier_score?: number; margin_mae?: number; margin_sigma?: number; total_sigma?: number; games: number } | null;
  player_training: { trained_at: string; rows: number; metrics: Record<string, number> } | null;
  roi_note: string;
}

const MARKET_LABEL: Record<string, string> = { pts: "Pontos", reb: "Rebotes", ast: "Assistências", pra: "PTS+REB+AST" };
const axis = { fontSize: 10, fill: "var(--muted-foreground)" };

function CalibrationChart({ curve }: { curve: Score["calibration"] }) {
  return (
    <div className="h-64 w-full">
      <ResponsiveContainer>
        <ComposedChart data={curve} margin={{ top: 8, right: 12, bottom: 4, left: -10 }}>
          <CartesianGrid stroke="var(--border)" />
          <XAxis type="number" dataKey="predicted" domain={[0, 1]} tickFormatter={(v) => `${Math.round(v * 100)}%`} tick={axis} name="Prevista" />
          <YAxis type="number" dataKey="observed" domain={[0, 1]} tickFormatter={(v) => `${Math.round(v * 100)}%`} tick={axis} name="Observada" />
          <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} stroke="var(--muted-foreground)" strokeDasharray="4 3" />
          <Tooltip
            contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 }}
            formatter={(value, name) => [pct(Number(value)), name === "observed" ? "Observada" : "Prevista"]}
          />
          <Line dataKey="observed" stroke="var(--chart-1)" strokeWidth={2} dot={false} isAnimationActive={false} />
          <Scatter dataKey="observed" fill="var(--chart-1)" />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function ModelsPage() {
  const perf = useApi<Performance>("/api/model/performance");
  const d = perf.data;
  const o = d?.props.overall;

  return (
    <>
      <PageHeader
        eyebrow="Model Performance Center"
        title="Os modelos acertam o quanto dizem?"
        description="Walk-forward em 4 temporadas: treino só com o passado, escolha na validação, nota no teste. Um modelo só entra em produção se vencer o método atual com evidência."
      />
      <MlCenter />
      <h2 className="border-t border-border pt-6 text-lg font-semibold">Modelos da plataforma hoje</h2>
      {perf.error && <ErrorState error={perf.error} onRetry={perf.reload} />}
      {perf.loading && !d && <LoadingGrid rows={4} className="xl:grid-cols-4" />}
      {d && (
        <>
          <Section title="Props de jogadores (probabilidade crua do modelo)" hint={d.props.start && d.props.end ? `${shortDate(d.props.start)}–${shortDate(d.props.end)}` : undefined}>
            {o ? (
              <>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <StatTile label="Previsões avaliadas" value={o.n.toLocaleString("pt-BR")} />
                  <StatTile label="Brier score" value={num(o.brier, 4)} detail={`referência constante: ${num(o.brier_reference, 4)}`} tone={o.brier <= o.brier_reference ? "positive" : "negative"} />
                  <StatTile label="Log loss" value={num(o.log_loss, 4)} detail="menor é melhor" />
                  <StatTile label="Taxa de over real" value={pct(o.over_rate)} detail={`prob. média prevista: ${pct(o.mean_probability)}`} />
                </div>
                <div className="grid gap-6 lg:grid-cols-2">
                  <div className="rounded-xl border border-border bg-card p-4">
                    <p className="mb-2 text-sm font-medium">Curva de calibração</p>
                    <CalibrationChart curve={o.calibration} />
                    <p className="text-xs text-muted-foreground">Pontos sobre a diagonal = calibrado. Acima: o modelo subestima; abaixo: superestima.</p>
                  </div>
                  <div className="space-y-3">
                    <div className="overflow-x-auto rounded-xl border border-border bg-card">
                      <table className="tabular w-full text-sm">
                        <thead><tr className="border-b border-border text-xs text-muted-foreground">
                          {["Mercado", "N", "Brier", "Ref.", "Log loss"].map((h, i) => <th key={h} className={`px-3 py-2 font-medium ${i ? "text-right" : "text-left"}`}>{h}</th>)}
                        </tr></thead>
                        <tbody>
                          {Object.entries(d.props.by_market ?? {}).map(([m, s]) => (
                            <tr key={m} className="border-b border-border/60 last:border-0">
                              <td className="px-3 py-2">{MARKET_LABEL[m] ?? m}</td>
                              <td className="px-3 py-2 text-right">{s.n}</td>
                              <td className={`px-3 py-2 text-right ${s.brier <= s.brier_reference ? "text-positive" : "text-negative"}`}>{num(s.brier, 4)}</td>
                              <td className="px-3 py-2 text-right text-muted-foreground">{num(s.brier_reference, 4)}</td>
                              <td className="px-3 py-2 text-right">{num(s.log_loss, 4)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {d.prop_calibration && (
                      <p className="rounded-xl border border-border bg-card px-4 py-3 text-sm text-muted-foreground">
                        A plataforma aplica calibração de Platt sobre essas probabilidades (inclinação {num(d.prop_calibration.slope, 2)}, {d.prop_calibration.n.toLocaleString("pt-BR")} previsões). Inclinação bem abaixo de 1 indica que o modelo cru é confiante demais; por isso os cards mostram a probabilidade calibrada.
                      </p>
                    )}
                    <p className="text-xs text-muted-foreground">{d.props.method}</p>
                  </div>
                </div>
              </>
            ) : (
              <p className="text-sm text-muted-foreground">Histórico insuficiente para o backtest.</p>
            )}
          </Section>

          <Section title="Modelo de times (vitória, margem e total)">
            {d.team ? (
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <StatTile label="Acurácia (vencedor)" value={pct(d.team.accuracy)} detail={`${d.team.games.toLocaleString("pt-BR")} jogos na base`} />
                <StatTile label="Brier / Log loss" value={num(d.team.brier_score, 3)} detail={`log loss ${num(d.team.log_loss, 3)}`} />
                <StatTile label="Erro da margem (MAE)" value={num(d.team.margin_mae)} detail={`desvio ±${num(d.team.margin_sigma)}`} />
                <StatTile label="Desvio do total" value={`±${num(d.team.total_sigma)}`} detail="usado nos mercados de total" />
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">Sem jogos suficientes para avaliar.</p>
            )}
          </Section>

          {d.player_training && (
            <Section title="Último treino do modelo de pontos" hint={d.player_training.trained_at}>
              <div className="flex flex-wrap gap-2 text-xs">
                {Object.entries(d.player_training.metrics).filter(([, v]) => typeof v === "number").slice(0, 10).map(([k, v]) => (
                  <span key={k} className="tabular rounded-full border border-border bg-card px-3 py-1">{k} <strong>{num(v, 3)}</strong></span>
                ))}
              </div>
            </Section>
          )}
          <p className="rounded-xl border border-grade-moderate/40 bg-grade-moderate/10 px-4 py-3 text-sm">{d.roi_note} ROI sozinho não prova que um modelo é bom: com poucas apostas, ele é dominado pela sorte.</p>
        </>
      )}
      <Disclaimer />
    </>
  );
}
