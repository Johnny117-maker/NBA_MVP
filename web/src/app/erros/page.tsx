"use client";

import { AlertTriangle, FlaskConical, TrendingDown } from "lucide-react";
import { useState } from "react";

import { Disclaimer, EmptyState, ErrorState, LoadingGrid, PageHeader, Section } from "@/components/common";
import { useApi } from "@/lib/api";
import { num, signedPct } from "@/lib/format";
import { type ErrorReport, type Insight, MARKET_LABEL } from "@/lib/ml";
import { cn } from "@/lib/utils";

function InsightCard({ item }: { item: Insight }) {
  const correction = item.correction;
  const validated = correction?.status === "Melhora fora da amostra";
  return (
    <article className="space-y-3 rounded-xl border border-border bg-card p-4">
      <header className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[11px] font-medium tracking-wider text-muted-foreground uppercase">{MARKET_LABEL[item.market] ?? item.market}</p>
          <h3 className="font-semibold">{item.problem}</h3>
        </div>
        <span className={cn("rounded-full px-2 py-0.5 text-xs font-medium", item.excess_bias > 0 ? "bg-negative/15 text-negative" : "bg-primary/15 text-primary")}>
          {item.excess_bias > 0 ? "Superestima" : "Subestima"}
        </span>
      </header>
      <p className="text-sm">{item.finding}</p>
      <dl className="tabular grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
        <div><dt className="text-muted-foreground">Observações</dt><dd className="font-medium">{item.n.toLocaleString("pt-BR")} ({item.games} jogos)</dd></div>
        <div><dt className="text-muted-foreground">Viés extra (IC 95%)</dt><dd className="font-medium">{num(item.excess_bias, 2)} ({num(item.excess_bias_ci95[0], 2)} a {num(item.excess_bias_ci95[1], 2)})</dd></div>
        <div><dt className="text-muted-foreground">q-valor (BH)</dt><dd className="font-medium">{item.q_value < 0.001 ? "< 0,001" : num(item.q_value, 3)}</dd></div>
        <div><dt className="text-muted-foreground">Impacto</dt><dd className="font-medium">MAE {num(item.segment_mae, 2)} vs {num(item.market_mae, 2)}</dd></div>
      </dl>
      <p className="text-xs text-muted-foreground">
        <strong className="text-foreground">Possível explicação:</strong> {item.explanation}
      </p>
      <p className="text-xs text-muted-foreground">
        <strong className="text-foreground">Ação recomendada:</strong> {item.action}
      </p>
      <div className={cn("flex items-start gap-2 rounded-lg px-3 py-2 text-xs", validated ? "bg-positive/10" : "bg-muted")}>
        <FlaskConical className={cn("mt-0.5 size-3.5 shrink-0", validated ? "text-positive" : "text-muted-foreground")} aria-hidden />
        <span>
          <strong>Validação da correção:</strong> {correction?.status}
          {correction?.relative_improvement !== undefined && (
            <> · MAE {signedPct(-correction.relative_improvement, 2)} no segmento, melhor em {correction.folds_improved}/{correction.folds} janelas seguintes</>
          )}
        </span>
      </div>
    </article>
  );
}

export default function ErrorsPage() {
  const { data, error, loading, reload } = useApi<ErrorReport>("/api/ml/errors");
  const [market, setMarket] = useState("todos");
  const insights = (data?.insights ?? []).filter((i) => market === "todos" || i.market === market);
  const segments = (data?.segments ?? []).filter((i) => market === "todos" || i.market === market);
  const markets = Array.from(new Set((data?.segments ?? []).map((s) => s.market)));

  return (
    <>
      <PageHeader
        eyebrow="Prediction Error Intelligence"
        title="O que o sistema aprende com os erros"
        description="Vieses sistemáticos nas previsões fora da amostra, com intervalo de confiança e correção para testes múltiplos. Uma correção só conta se melhorar a janela seguinte, sem ter visto ela."
      />
      {error && <ErrorState error={error} onRetry={reload} />}
      {loading && !data && <LoadingGrid rows={4} />}
      {data && !data.available && <EmptyState title="Motor de aprendizado ainda não rodou">{data.reason}</EmptyState>}
      {data?.available && (
        <>
          <div className="flex flex-wrap items-center gap-1" role="radiogroup" aria-label="Mercado">
            {["todos", ...markets].map((m) => (
              <button key={m} role="radio" aria-checked={market === m} onClick={() => setMarket(m)}
                className={cn("rounded-full border px-3 py-1 text-xs", market === m ? "border-primary bg-primary/15 text-primary" : "border-border text-muted-foreground hover:text-foreground")}>
                {m === "todos" ? "Todos" : MARKET_LABEL[m] ?? m}
              </button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            Critérios: ao menos {data.thresholds.min_rows} previsões e {data.thresholds.min_games} jogos; q-valor &lt; {data.thresholds.alpha}; viés extra de pelo menos{" "}
            {Math.round(data.thresholds.min_effect * 100)}% do MAE do mercado. Correlação não é causa: as explicações são hipóteses a testar.
          </p>

          {data.drift.some((d) => d.degraded) && (
            <div className="flex gap-3 rounded-xl border border-grade-moderate/40 bg-grade-moderate/10 px-4 py-3 text-sm">
              <TrendingDown className="mt-0.5 size-4 shrink-0 text-grade-moderate" aria-hidden />
              <div>
                <p className="font-medium">Perda de desempenho recente</p>
                <ul className="text-muted-foreground">
                  {data.drift.filter((d) => d.degraded).map((d) => (
                    <li key={d.market}>
                      {MARKET_LABEL[d.market] ?? d.market}: vantagem sobre o método atual caiu de {signedPct(d.previous_gain)} (média anterior) para {signedPct(d.last_gain)} em {d.last_fold}.
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          <Section title="Vieses encontrados" hint={`${insights.length} com evidência`}>
            {insights.length ? (
              <div className="grid gap-3 lg:grid-cols-2">
                {insights.map((item) => <InsightCard key={`${item.market}-${item.segment}`} item={item} />)}
              </div>
            ) : (
              <EmptyState title="Nenhum viés passou nos critérios">Sem evidência suficiente não há o que corrigir.</EmptyState>
            )}
          </Section>

          <Section title="Todos os contextos testados">
            <div className="overflow-x-auto rounded-xl border border-border bg-card">
              <table className="tabular w-full text-xs">
                <thead>
                  <tr className="border-b border-border text-muted-foreground">
                    {["Mercado", "Contexto", "N", "Jogos", "Viés extra", "q-valor", "Situação"].map((h, i) => (
                      <th key={h} className={cn("px-3 py-2 font-medium", i > 1 ? "text-right" : "text-left")}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {segments.map((s) => (
                    <tr key={`${s.market}-${s.segment}`} className="border-b border-border/60 last:border-0">
                      <td className="px-3 py-1.5">{MARKET_LABEL[s.market] ?? s.market}</td>
                      <td className="px-3 py-1.5">{s.problem}</td>
                      <td className="px-3 py-1.5 text-right">{s.n.toLocaleString("pt-BR")}</td>
                      <td className="px-3 py-1.5 text-right">{s.games}</td>
                      <td className="px-3 py-1.5 text-right">{s.excess_bias !== undefined ? num(s.excess_bias, 2) : "—"}</td>
                      <td className="px-3 py-1.5 text-right">{s.q_value !== undefined ? (s.q_value < 0.001 ? "< 0,001" : num(s.q_value, 3)) : "—"}</td>
                      <td className={cn("px-3 py-1.5 text-right", s.status === "Viés significativo" ? "text-grade-moderate" : "text-muted-foreground")}>{s.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>

          <div className="grid gap-6 lg:grid-cols-2">
            {([["by_player", "Maiores vieses por jogador", "player_name", "mín. 40 previsões"], ["by_opponent", "Vieses por adversário", "opponent", "mín. 200 previsões"]] as const).map(([key, title, label, hint]) => (
              <Section key={key} title={title} hint={hint}>
                <div className="overflow-x-auto rounded-xl border border-border bg-card">
                  <table className="tabular w-full text-xs">
                    <thead>
                      <tr className="border-b border-border text-muted-foreground">
                        {["Mercado", key === "by_player" ? "Jogador" : "Adversário", "N", "Viés", "MAE"].map((h, i) => (
                          <th key={h} className={cn("px-3 py-2 font-medium", i > 1 ? "text-right" : "text-left")}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {(data[key] as Record<string, string | number>[])
                        .filter((r) => market === "todos" || r.market === market)
                        .slice(0, 15)
                        .map((r) => (
                          <tr key={`${r.market}-${r[label]}`} className="border-b border-border/60 last:border-0">
                            <td className="px-3 py-1.5">{MARKET_LABEL[String(r.market)] ?? r.market}</td>
                            <td className="px-3 py-1.5">{r[label]}</td>
                            <td className="px-3 py-1.5 text-right">{r.n}</td>
                            <td className={cn("px-3 py-1.5 text-right", Number(r.bias) > 0 ? "text-negative" : "text-primary")}>{num(Number(r.bias), 2)}</td>
                            <td className="px-3 py-1.5 text-right">{num(Number(r.mae), 2)}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </Section>
            ))}
          </div>
          <p className="flex items-center gap-2 text-xs text-muted-foreground">
            <AlertTriangle className="size-3.5" aria-hidden /> Viés por jogador com poucas dezenas de jogos é instável; use como pista, não como regra.
          </p>
        </>
      )}
      <Disclaimer />
    </>
  );
}
