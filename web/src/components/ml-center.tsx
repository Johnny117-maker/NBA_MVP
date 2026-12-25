"use client";

import { CheckCircle2, CircleX } from "lucide-react";
import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { EmptyState, ErrorState, LoadingGrid, Section, StatTile } from "@/components/common";
import { useApi } from "@/lib/api";
import { num, pct, shortDate, signedPct } from "@/lib/format";
import { MARKET_LABEL, MODEL_LABEL, type MarketSummary, type ModelRow, type Performance } from "@/lib/ml";
import { cn } from "@/lib/utils";

const axis = { fontSize: 10, fill: "var(--muted-foreground)" };
const tooltip = { background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 };
const STATUS: Record<ModelRow["status"], { label: string; tone: string }> = {
  producao: { label: "Em produção", tone: "text-positive" },
  candidato: { label: "Candidato", tone: "text-grade-moderate" },
  rejeitado: { label: "Reprovado", tone: "text-negative" },
  aposentado: { label: "Aposentado", tone: "text-muted-foreground" },
};
const CHECK_LABEL: Record<string, string> = {
  volume: "Volume mínimo",
  janelas: "Janelas suficientes",
  melhora_minima: "Melhora ≥ 1%",
  consistencia: "Melhor em ≥ 75% das janelas",
  intervalo_confianca: "IC 95% abaixo de zero",
  log_loss: "Log loss melhor que a melhor referência",
  janela_reservada: "Melhor em jogos nunca vistos",
  calibracao_brier: "Brier ≤ atual e constante",
  calibracao_ece: "ECE ≤ 0,03",
  sem_vazamento: "Sem variáveis tardias",
};

function ModelsTable({ models }: { models: ModelRow[] }) {
  const latest = new Map<string, ModelRow>();
  for (const m of models) if (!latest.has(m.market)) latest.set(m.market, m);
  const production = models.filter((m) => m.status === "producao");
  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card">
      <table className="tabular w-full text-sm">
        <thead>
          <tr className="border-b border-border text-xs text-muted-foreground">
            {["Mercado", "Último candidato", "Melhora no MAE", "IC 95% da diferença", "Janelas", "Brier cand. / atual / const.", "ECE", "Em produção"].map((h, i) => (
              <th key={h} className={cn("px-3 py-2 font-medium", i ? "text-right" : "text-left")}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[...latest.values()].map((m) => {
            const g = m.gates;
            const prod = production.find((p) => p.market === m.market);
            return (
              <tr key={m.model_id} className="border-b border-border/60 align-top last:border-0">
                <td className="px-3 py-2 font-medium">{MARKET_LABEL[m.market] ?? m.market}</td>
                <td className="px-3 py-2 text-right">
                  <span className={STATUS[m.status].tone}>{STATUS[m.status].label}</span>
                  <span className="block text-[11px] text-muted-foreground">{m.version}</span>
                </td>
                <td className={cn("px-3 py-2 text-right font-semibold", g && g.improvement > 0 ? "text-positive" : "text-negative")}>
                  {g ? signedPct(g.improvement) : "—"}
                  {g && <span className="block text-[11px] font-normal text-muted-foreground">{num(g.mae_candidate, 3)} vs {num(g.mae_current, 3)}</span>}
                </td>
                <td className="px-3 py-2 text-right">{g ? `${num(g.mae_difference_ci95[0], 3)} a ${num(g.mae_difference_ci95[1], 3)}` : "—"}</td>
                <td className="px-3 py-2 text-right">{g ? `${g.fold_wins}/${g.folds}` : "—"}</td>
                <td className="px-3 py-2 text-right">
                  {g ? `${num(g.probability.brier_candidate, 4)} / ${num(g.probability.brier_current, 4)} / ${num(g.probability.brier_constant, 4)}` : "—"}
                </td>
                <td className="px-3 py-2 text-right">{g ? num(g.probability.ece_candidate, 3) : "—"}</td>
                <td className="px-3 py-2 text-right text-xs">{prod ? prod.version : <span className="text-muted-foreground">Método atual</span>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Checks({ model }: { model: ModelRow }) {
  if (!model.gates) return null;
  return (
    <ul className="grid gap-1 text-xs sm:grid-cols-2">
      {Object.entries(model.gates.checks).map(([key, ok]) => (
        <li key={key} className={cn("flex items-center gap-1.5", ok ? "text-foreground" : "text-negative")}>
          {ok ? <CheckCircle2 className="size-3.5 text-positive" aria-hidden /> : <CircleX className="size-3.5" aria-hidden />}
          {CHECK_LABEL[key] ?? key}
        </li>
      ))}
    </ul>
  );
}

function MarketDetail({ market, timeline }: { market: MarketSummary; timeline: Performance["timeline"] }) {
  const models = Object.entries(market.pooled)
    .map(([name, m]) => ({ name: MODEL_LABEL[name] ?? name, key: name, mae: m.mae }))
    .sort((a, b) => a.mae - b.mae);
  const months = timeline.filter((t) => t.market === market.market);
  const reliability = market.reliability ?? {};
  const bins = (reliability.selected ?? []).map((b, i) => ({
    predicted: b.predicted,
    candidato: b.observed,
    atual: reliability.metodo_atual?.[i]?.observed,
  }));
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="rounded-xl border border-border bg-card p-4">
        <p className="mb-2 text-sm font-medium">Desempenho dos modelos (MAE no teste, todas as janelas)</p>
        <div style={{ height: 40 + models.length * 26 }}>
          <ResponsiveContainer>
            <BarChart data={models} layout="vertical" margin={{ left: 40, right: 24 }}>
              <XAxis type="number" tick={axis} domain={["dataMin - 0.1", "dataMax + 0.05"]} tickFormatter={(v) => num(v, 2)} />
              <YAxis type="category" dataKey="name" tick={axis} width={150} />
              <Tooltip contentStyle={tooltip} formatter={(v) => num(Number(v), 3)} />
              <Bar dataKey="mae" fill="var(--chart-1)" radius={[0, 3, 3, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
      <div className="rounded-xl border border-border bg-card p-4">
        <p className="mb-2 text-sm font-medium">Evolução do MAE por mês (fora da amostra)</p>
        <div className="h-64">
          <ResponsiveContainer>
            <LineChart data={months} margin={{ top: 8, right: 12, left: -10 }}>
              <CartesianGrid stroke="var(--border)" />
              <XAxis dataKey="month" tick={axis} />
              <YAxis tick={axis} domain={["auto", "auto"]} tickFormatter={(v) => num(v, 1)} />
              <Tooltip contentStyle={tooltip} formatter={(v) => num(Number(v), 3)} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Line dataKey="mae_current" name="Método atual" stroke="var(--chart-5)" dot={false} strokeWidth={2} isAnimationActive={false} />
              <Line dataKey="mae_candidate" name="Seleção por validação" stroke="var(--chart-1)" dot={false} strokeWidth={2} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
      <div className="rounded-xl border border-border bg-card p-4">
        <p className="mb-2 text-sm font-medium">Previsão × resultado real (amostra de 400)</p>
        <div className="h-64">
          <ResponsiveContainer>
            <ScatterChart margin={{ top: 8, right: 12, left: -10 }}>
              <CartesianGrid stroke="var(--border)" />
              <XAxis type="number" dataKey="predicted" name="Previsto" tick={axis} />
              <YAxis type="number" dataKey="actual" name="Real" tick={axis} />
              <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 40, y: 40 }]} stroke="var(--muted-foreground)" strokeDasharray="4 3" ifOverflow="hidden" />
              <Tooltip contentStyle={tooltip} formatter={(v) => num(Number(v), 1)} />
              <Scatter data={market.scatter ?? []} fill="var(--chart-1)" fillOpacity={0.45} isAnimationActive={false} />
            </ScatterChart>
          </ResponsiveContainer>
        </div>
      </div>
      <div className="rounded-xl border border-border bg-card p-4">
        <p className="mb-2 text-sm font-medium">Calibração do over (linha de referência)</p>
        <div className="h-64">
          <ResponsiveContainer>
            <ComposedChart data={bins} margin={{ top: 8, right: 12, left: -10 }}>
              <CartesianGrid stroke="var(--border)" />
              <XAxis type="number" dataKey="predicted" domain={[0, 1]} tick={axis} tickFormatter={(v) => `${Math.round(v * 100)}%`} />
              <YAxis domain={[0, 1]} tick={axis} tickFormatter={(v) => `${Math.round(v * 100)}%`} />
              <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} stroke="var(--muted-foreground)" strokeDasharray="4 3" />
              <Tooltip contentStyle={tooltip} formatter={(v) => pct(Number(v))} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Line dataKey="candidato" name="Seleção por validação" stroke="var(--chart-1)" strokeWidth={2} isAnimationActive={false} />
              <Line dataKey="atual" name="Método atual" stroke="var(--chart-5)" strokeWidth={2} isAnimationActive={false} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
        <p className="text-xs text-muted-foreground">Sobre a diagonal = calibrado. Probabilidades calibradas na validação, medidas no teste.</p>
      </div>
      <div className="rounded-xl border border-border bg-card p-4 lg:col-span-2">
        <p className="mb-2 text-sm font-medium">Distribuição dos erros (previsto − real)</p>
        <div className="h-56">
          <ResponsiveContainer>
            <BarChart data={market.error_distribution ?? []} margin={{ top: 8, right: 12, left: -10 }}>
              <CartesianGrid stroke="var(--border)" />
              <XAxis dataKey="bin" tick={axis} tickFormatter={(v) => num(v, 0)} />
              <YAxis tick={axis} />
              <Tooltip contentStyle={tooltip} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="current" name="Método atual" fill="var(--chart-5)" isAnimationActive={false} />
              <Bar dataKey="candidate" name="Seleção por validação" fill="var(--chart-1)" isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
      <div className="overflow-x-auto rounded-xl border border-border bg-card lg:col-span-2">
        <table className="tabular w-full text-xs">
          <thead>
            <tr className="border-b border-border text-muted-foreground">
              {["Janela", "Treino", "Validação", "Teste", "Linhas de treino", "Escolhido na validação", "MAE teste (escolhido)", "MAE teste (atual)", "Brier teste (escolhido / atual)"].map((h, i) => (
                <th key={h} className={cn("px-3 py-2 font-medium", i > 3 ? "text-right" : "text-left")}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {market.folds.map((f) => {
              const p = f.probability[f.selected];
              return (
                <tr key={f.fold} className="border-b border-border/60 last:border-0">
                  <td className="px-3 py-1.5 font-medium">{f.fold}</td>
                  <td className="px-3 py-1.5 text-muted-foreground">{shortDate(f.train_period[0])}/{f.train_period[0].slice(2, 4)} – {shortDate(f.train_period[1])}/{f.train_period[1].slice(2, 4)}</td>
                  <td className="px-3 py-1.5 text-muted-foreground">{shortDate(f.validation_period[0])} – {shortDate(f.validation_period[1])}</td>
                  <td className="px-3 py-1.5">{shortDate(f.test_period[0])} – {shortDate(f.test_period[1])}/{f.test_period[1].slice(2, 4)}</td>
                  <td className="px-3 py-1.5 text-right">{f.train_rows.toLocaleString("pt-BR")}</td>
                  <td className="px-3 py-1.5 text-right">{MODEL_LABEL[f.selected] ?? f.selected}</td>
                  <td className="px-3 py-1.5 text-right">{num(f.test[f.selected].mae, 3)}</td>
                  <td className="px-3 py-1.5 text-right">{num(f.test.metodo_atual.mae, 3)}</td>
                  <td className="px-3 py-1.5 text-right">{p ? num(p.calibrated.brier, 4) : "—"} / {num(f.probability.metodo_atual.calibrated.brier, 4)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function MlCenter() {
  const { data, error, loading, reload } = useApi<Performance>("/api/ml/performance");
  const [market, setMarket] = useState("pts");
  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (loading && !data) return <LoadingGrid rows={4} className="xl:grid-cols-4" />;
  if (!data) return null;
  if (!data.available) return <EmptyState title="Motor de aprendizado ainda não rodou">{data.reason}</EmptyState>;
  const selected = data.markets.find((m) => m.market === market) ?? data.markets[0];
  const production = data.models.filter((m) => m.status === "producao");
  const marketModels = data.models.filter((m) => m.market === selected?.market);
  const overall = data.markets.map((m) => ({
    market: MARKET_LABEL[m.market] ?? m.market,
    atual: m.pooled.metodo_atual?.mae,
    candidato: m.folds.length ? m.folds.reduce((s, f) => s + f.test[f.selected].mae * f.test[f.selected].n, 0) / m.folds.reduce((s, f) => s + f.test[f.selected].n, 0) : null,
  }));
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile label="Histórico usado" value={data.data.rows.toLocaleString("pt-BR")} detail={`${data.data.seasons.length} temporadas · ${shortDate(data.data.first_day)}/${data.data.first_day.slice(2, 4)} a ${shortDate(data.data.last_day)}`} />
        <StatTile label="Janelas de teste" value={data.folds.length} detail="walk-forward, sem dados futuros" />
        <StatTile label="Modelos em produção" value={production.length} detail={production.length ? production.map((m) => MARKET_LABEL[m.market]).join(", ") : "nenhum aprovado: segue o método atual"} />
        <StatTile label="Último experimento" value={shortDate(data.created_at.slice(0, 10))} detail={`${data.features.length} variáveis pré-jogo`} />
      </div>

      <Section title="Modelos por mercado" hint="Critérios medidos só no teste, fora da amostra">
        <ModelsTable models={data.models} />
      </Section>

      <Section title="Erro médio por mercado" hint="MAE no teste: método atual × seleção por validação">
        <div className="h-60 rounded-xl border border-border bg-card p-3">
          <ResponsiveContainer>
            <BarChart data={overall} margin={{ top: 8, right: 12, left: -10 }}>
              <CartesianGrid stroke="var(--border)" />
              <XAxis dataKey="market" tick={axis} />
              <YAxis tick={axis} />
              <Tooltip contentStyle={tooltip} formatter={(v) => num(Number(v), 3)} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="atual" name="Método atual" fill="var(--chart-5)" isAnimationActive={false} />
              <Bar dataKey="candidato" name="Seleção por validação" fill="var(--chart-1)" isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Section>

      <Section title="Detalhe do mercado">
        <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Mercado">
          {data.markets.map((m) => (
            <button key={m.market} role="radio" aria-checked={selected?.market === m.market} onClick={() => setMarket(m.market)}
              className={cn("rounded-full border px-3 py-1 text-xs", selected?.market === m.market ? "border-primary bg-primary/15 text-primary" : "border-border text-muted-foreground hover:text-foreground")}>
              {MARKET_LABEL[m.market] ?? m.market}
            </button>
          ))}
        </div>
        {marketModels[0] && (
          <div className="space-y-2 rounded-xl border border-border bg-card p-4">
            <p className="text-sm">
              <span className={STATUS[marketModels[0].status].tone}>{STATUS[marketModels[0].status].label}</span>
              <span className="text-muted-foreground"> · {marketModels[0].reason}</span>
            </p>
            <Checks model={marketModels[0]} />
          </div>
        )}
        {selected && <MarketDetail market={selected} timeline={data.timeline} />}
      </Section>

      <Section title="Desempenho prospectivo (previsões registradas antes dos jogos)" hint={data.prospective.first_day ? `desde ${shortDate(data.prospective.first_day)}` : undefined}>
        {data.prospective.settled === 0 ? (
          <EmptyState title={`${data.prospective.recorded.toLocaleString("pt-BR")} previsões registradas, nenhuma liquidada ainda`}>
            A memória de previsões começou agora. Os resultados entram na atualização diária (07:00 e 12:00) ou no botão “Liquidar encerrados” do Tracker; sem amostra, nenhum número é exibido.
          </EmptyState>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <table className="tabular w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-muted-foreground">
                  {["Mercado", "Liquidadas", "MAE projeção", "Acerto", "Prob. média", "Brier", "Cotadas", "Brier modelo / casa", "ROI (1 un.)"].map((h, i) => (
                    <th key={h} className={cn("px-3 py-2 font-medium", i ? "text-right" : "text-left")}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.prospective.markets.map((m) => (
                  <tr key={`${m.market}-${m.source}`} className="border-b border-border/60 last:border-0">
                    <td className="px-3 py-2">
                      {MARKET_LABEL[m.market] ?? m.market}
                      <span className="block text-[11px] text-muted-foreground">{m.source === "ml" ? "Modelo aprendido" : "Método atual"}</span>
                    </td>
                    <td className="px-3 py-2 text-right">{m.settled}</td>
                    <td className="px-3 py-2 text-right">{num(m.mae, 2)}</td>
                    <td className="px-3 py-2 text-right">{pct(m.hit_rate)}</td>
                    <td className="px-3 py-2 text-right">{pct(m.mean_probability)}</td>
                    <td className="px-3 py-2 text-right">{num(m.brier, 4)}</td>
                    <td className="px-3 py-2 text-right">{m.priced}</td>
                    <td
                      className={cn(
                        "px-3 py-2 text-right",
                        m.brier_priced !== null && m.brier_book !== null && m.brier_priced > m.brier_book && "text-negative",
                      )}
                      title="Nas mesmas linhas cotadas. Menor é melhor; em vermelho quando a casa (1/odd) acerta mais que o modelo."
                    >
                      {num(m.brier_priced, 4)} / {num(m.brier_book, 4)}
                      {m.alert && (
                        <span className="block text-[11px] font-medium text-negative" title={`Últimos 21 dias, ${m.alert_n} linhas cotadas: o modelo erra mais que a casa além do que a sorte explica (+${num(m.alert_gap, 4)} de Brier). Só aviso: as picks continuam saindo.`}>
                          Alarme: pior que a casa
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right">{signedPct(m.roi_flat)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data.prospective.note && <p className="text-xs text-muted-foreground">{data.prospective.note} CLV e lucro acumulado ficam no Bet Tracker.</p>}
      </Section>

      <Section title="Em teste, sem mudar os palpites">
        {data.prospective.shadow.length === 0 ? (
          <EmptyState title="Nenhuma linha real liquidada com a chance alternativa ainda">
            O motor grava duas chances alternativas ao lado da usada nos palpites. A comparação aparece depois dos primeiros resultados.
          </EmptyState>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <table className="tabular w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-muted-foreground">
                  {["Ideia", "Mercado", "Linhas", "Jogos", "Log loss em uso / em teste", "Diferença (IC 95%)", "Resultado"].map((h, i) => (
                    <th key={h} className={cn("px-3 py-2 font-medium", i > 1 ? "text-right" : "text-left")}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.prospective.shadow.map((s) => (
                  <tr key={`${s.idea}-${s.market}`} className="border-b border-border/60 last:border-0">
                    <td className="px-3 py-2">{s.idea === "motor" ? "Motor alternativo" : "Mistura com o mercado, peso ajustado"}</td>
                    <td className="px-3 py-2">{MARKET_LABEL[s.market] ?? s.market}</td>
                    <td className="px-3 py-2 text-right">{s.n}</td>
                    <td className="px-3 py-2 text-right">{s.games}</td>
                    <td className="px-3 py-2 text-right">{num(s.log_loss_served, 4)} / {num(s.log_loss_shadow, 4)}</td>
                    <td className="px-3 py-2 text-right">{num(s.difference, 4)} ({num(s.ci95[0], 4)} a {num(s.ci95[1], 4)})</td>
                    <td className="px-3 py-2 text-right">{s.verdict === "melhor" ? "Melhor" : s.verdict === "pior" ? "Pior" : "Sem prova ainda"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="text-xs text-muted-foreground">Menor é melhor. Uma ideia só passa a valer nos palpites se o intervalo inteiro ficar abaixo de zero, com pelo menos 50 jogos.</p>
      </Section>
    </>
  );
}
