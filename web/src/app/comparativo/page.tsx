"use client";

import { ExternalLink } from "lucide-react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { Disclaimer, EmptyState, ErrorState, LoadingGrid, PageHeader, Section } from "@/components/common";
import { useApi } from "@/lib/api";
import { money, num, pct, shortDate, signedPct } from "@/lib/format";
import { cn } from "@/lib/utils";

interface Summary { days: number; since: string | null; settled: number; wins: number; win_rate: number | null; profit: number; roi: number | null }
interface Day { date: string; settled: number; wins: number; staked: number; profit: number }
interface Source { key: string; name: string; url: string | null; error: string | null; daily: Day[]; same_days: Summary; season: Summary }
interface Pick { selection: string; matchup: string; market: string; side: string; line: number | null; odds: number | null; status: string }
interface Comparison {
  sources: Source[];
  curve: ({ date: string } & Record<string, number | null>)[];
  today: { key: string; name: string; picks: Pick[] }[];
}

const COLORS: Record<string, string> = { nosso: "var(--chart-3)", proplab: "var(--chart-1)", lazyedge: "var(--chart-2)" };
const tone = (value: number) => (value >= 0 ? "text-positive" : "text-negative");
const card = "overflow-x-auto rounded-xl border border-border bg-card";

function Heads({ labels }: { labels: string[] }) {
  return (
    <thead><tr className="border-b border-border text-xs text-muted-foreground">
      {labels.map((label, i) => <th key={label} scope="col" className={cn("px-3 py-2 font-medium", i ? "text-right" : "text-left")}>{label}</th>)}
    </tr></thead>
  );
}

function ResultTable({ sources, period }: { sources: Source[]; period: "same_days" | "season" }) {
  return (
    <div className={card}>
      <table className="tabular w-full text-sm">
        <Heads labels={["Fonte", "Desde", "Dias", "Palpites", "Acertos", "Acerto", "Lucro (unid.)", "Retorno"]} />
        <tbody>
          {sources.map((source) => {
            const s = source[period];
            return (
              <tr key={source.key} className={cn("border-b border-border/60 last:border-0", source.key === "nosso" && "bg-accent/50 font-medium")}>
                <th scope="row" className="px-3 py-2 text-left font-medium">
                  {source.url ? (
                    <a href={source.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline-offset-4 hover:underline">
                      {source.name} <ExternalLink className="size-3 text-muted-foreground" aria-label="abre o site" />
                    </a>
                  ) : source.name}
                </th>
                <td className="px-3 py-2 text-right text-muted-foreground">{s.since ? shortDate(s.since) : "—"}</td>
                <td className="px-3 py-2 text-right">{s.days}</td>
                <td className="px-3 py-2 text-right">{num(s.settled, 0)}</td>
                <td className="px-3 py-2 text-right">{num(s.wins, 0)}</td>
                <td className="px-3 py-2 text-right">{pct(s.win_rate)}</td>
                <td className={cn("px-3 py-2 text-right", s.days > 0 && tone(s.profit))}>{s.days ? money(s.profit) : "—"}</td>
                <td className={cn("px-3 py-2 text-right", s.roi != null && tone(s.roi))}>{signedPct(s.roi)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function ComparisonPage() {
  const { data, error, reload } = useApi<Comparison>("/api/external-picks");
  const sources = data?.sources ?? [];
  const days = [...(data?.curve ?? [])].reverse();

  return (
    <>
      <PageHeader
        eyebrow="Comparativo"
        title="Nossas automáticas × ferramentas gratuitas"
        description="Compara as apostas automáticas com o resultado que duas ferramentas gratuitas publicam: PropLab (servidor MCP, cerca de 10 props por dia) e LazyEdge (plugin e MCP, todos os props de pontos, rebotes e assistências na linha principal). Esta página só lê: nada daqui muda os nossos palpites nem o Bet Tracker."
      />
      {error && <ErrorState error={error} onRetry={reload} />}
      {!data && !error && <LoadingGrid rows={3} />}
      {sources.filter((s) => s.error).map((s) => (
        <p key={s.key} role="alert" className="rounded-xl border border-grade-moderate/40 bg-grade-moderate/10 px-4 py-3 text-sm">
          {s.name}: {s.error}. Os números desta fonte podem estar incompletos.
        </p>
      ))}

      {data && (
        <>
          <Section title="Mesmos dias" hint="só os dias em que as nossas automáticas já fecharam">
            {days.length > 0 ? <ResultTable sources={sources} period="same_days" /> : <EmptyState title="Nenhum dia de automáticas fechado ainda">Liquide os jogos encerrados no Bet Tracker.</EmptyState>}
            <p className="text-xs text-muted-foreground">
              Compare pelo retorno (lucro ÷ total apostado): o LazyEdge conta centenas de palpites por dia, e o lucro em unidades cresce com a quantidade. O preço dele é o dos mercados de previsão, sem descontar a taxa. Com poucas centenas de palpites, a diferença entre as fontes pode ser só sorte.
            </p>
          </Section>

          {days.length > 0 && (
            <Section title="Retorno acumulado" hint="lucro ÷ total apostado até o dia, nos mesmos dias">
              <div className="h-64 rounded-xl border border-border bg-card p-3">
                <ResponsiveContainer>
                  <LineChart data={data.curve} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                    <CartesianGrid stroke="var(--border)" />
                    <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} />
                    <YAxis tickFormatter={(v) => pct(Number(v), 0)} tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} />
                    <Tooltip contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 }} formatter={(v) => signedPct(Number(v))} labelFormatter={(d) => shortDate(String(d))} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    {sources.map((s) => <Line key={s.key} dataKey={s.key} name={s.name} stroke={COLORS[s.key]} strokeWidth={2} dot={data.curve.length < 15} connectNulls isAnimationActive={false} />)}
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </Section>
          )}

          {days.length > 0 && (
            <Section title="Dia a dia" hint="acertos/palpites e lucro em unidades">
              <div className={cn(card, "max-h-128 overflow-y-auto")}>
                <table className="tabular w-full text-sm">
                  <Heads labels={["Data", ...sources.map((s) => s.name)]} />
                  <tbody>
                    {days.map(({ date }) => (
                      <tr key={date} className="border-b border-border/60 last:border-0">
                        <th scope="row" className="px-3 py-2 text-left font-normal text-muted-foreground">{shortDate(date)}</th>
                        {sources.map((s) => {
                          const d = s.daily.find((row) => row.date === date);
                          return (
                            <td key={s.key} className="px-3 py-2 text-right">
                              {d ? <>{d.wins}/{d.settled} <span className={cn("ml-2 inline-block w-16", tone(d.profit))}>{money(d.profit)}</span></> : <span className="text-muted-foreground">—</span>}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Section>
          )}

          <Section title="Temporada" hint="tudo o que cada fonte já tem fechado, desde a data indicada">
            <ResultTable sources={sources} period="season" />
          </Section>

          <Section title="Palpites de hoje">
            <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
              {data.today.map((list) => (
                <div key={list.key} className="space-y-2">
                  <h3 className="text-sm font-medium">{list.name} <span className="tabular text-xs text-muted-foreground">{list.picks.length}</span></h3>
                  {list.picks.length > 0 ? (
                    <div className={card}>
                      <table className="tabular w-full text-sm">
                        <Heads labels={["Palpite", "Odd", "Status"]} />
                        <tbody>
                          {list.picks.map((p) => (
                            <tr key={`${p.selection}|${p.market}`} className="border-b border-border/60 last:border-0">
                              <td className="px-3 py-2">
                                <span className="font-medium">{p.selection}</span>{" "}
                                <span className="text-xs text-muted-foreground">{p.market} {p.side} {p.line ?? ""} · {p.matchup}</span>
                              </td>
                              <td className="px-3 py-2 text-right">{num(p.odds, 2)}</td>
                              <td className="px-3 py-2 text-right text-muted-foreground capitalize">{p.status}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : <EmptyState title="Nenhum palpite publicado para hoje" />}
                </div>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">O LazyEdge só abre de graça os palpites de um jogo por dia; por isso aqui entra apenas o resultado dele.</p>
          </Section>
        </>
      )}
      <Disclaimer />
    </>
  );
}
