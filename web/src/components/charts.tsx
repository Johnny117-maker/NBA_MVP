"use client";

import { Bar, BarChart, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import type { RecentGame } from "@/lib/api";
import { num, shortDate, signed } from "@/lib/format";

/**
 * Linha da casa × projeção do modelo numa mesma escala.
 * A faixa clara é o intervalo de 80% da projeção; o traço vertical é a linha.
 * A cor segue a probabilidade do lado, não a diferença: em contagens assimétricas a média
 * fica acima da mediana, e o Under pode ser o mais provável com a projeção acima da linha.
 */
export function LineVsProjection({
  line,
  projection,
  low,
  high,
  probability,
}: {
  line: number;
  projection: number;
  low: number | null;
  high: number | null;
  probability: number;
}) {
  const lo = Math.min(line, projection, low ?? projection) * 0.85;
  const hi = Math.max(line, projection, high ?? projection) * 1.1 + 0.5;
  const x = (v: number) => `${((v - lo) / (hi - lo)) * 100}%`;
  const diff = projection - line;
  const favorable = probability >= 0.5;
  return (
    <div className="space-y-1.5" aria-label={`Linha ${num(line)}, projeção ${num(projection)}`}>
      <div className="relative h-8">
        <div className="absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-border" />
        {low !== null && high !== null && (
          <div
            className="absolute top-1/2 h-2.5 -translate-y-1/2 rounded-full bg-primary/20"
            style={{ left: x(low), width: `calc(${x(high)} - ${x(low)})` }}
            title={`Intervalo de 80%: ${num(low, 0)} a ${num(high, 0)}`}
          />
        )}
        <div
          className={`absolute top-1/2 h-1 -translate-y-1/2 ${favorable ? "bg-positive/60" : "bg-negative/50"}`}
          style={{ left: x(Math.min(line, projection)), width: `calc(${x(Math.max(line, projection))} - ${x(Math.min(line, projection))})` }}
        />
        <div className="absolute top-0 h-8 w-0.5 bg-foreground" style={{ left: x(line) }} title={`Linha ${num(line)}`} />
        <div
          className="absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-background bg-primary"
          style={{ left: x(projection) }}
          title={`Projeção ${num(projection)}`}
        />
      </div>
      <div className="tabular flex justify-between text-xs text-muted-foreground">
        <span>
          Linha <strong className="text-foreground">{num(line)}</strong>
        </span>
        <span
          className={favorable ? "text-positive" : "text-negative"}
          title="Projeção = média. A cor indica se o lado do palpite tem 50% ou mais de chance."
        >
          {signed(diff)} vs linha
        </span>
        <span>
          Projeção <strong className="text-primary">{num(projection)}</strong>
        </span>
      </div>
    </div>
  );
}

/** Últimos jogos do jogador contra a linha: verde acima, cinza abaixo. */
export function HistoryVsLine({ games, line, height = 180 }: { games: RecentGame[]; line: number | null; height?: number }) {
  if (!games.length) return null;
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer>
        <BarChart data={games} margin={{ top: 8, right: 8, bottom: 0, left: -18 }}>
          <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} tickLine={false} axisLine={false} />
          <YAxis tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} tickLine={false} axisLine={false} width={40} />
          <Tooltip
            cursor={{ fill: "var(--accent)" }}
            contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 }}
            labelFormatter={(value) => `${shortDate(String(value))}`}
            formatter={(value, _name, item) => [`${num(Number(value), 0)} (${num(item.payload.minutes, 0)} min) vs ${item.payload.opponent}`, "Resultado"]}
          />
          <Bar dataKey="value" radius={[3, 3, 0, 0]}>
            {games.map((g) => (
              <Cell key={g.date} fill={line !== null && g.value > line ? "var(--positive)" : "var(--chart-5)"} />
            ))}
          </Bar>
          {line !== null && (
            <ReferenceLine y={line} stroke="var(--foreground)" strokeDasharray="4 3" label={{ value: `Linha ${num(line)}`, fill: "var(--foreground)", fontSize: 10, position: "insideTopRight" }} />
          )}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function Sparkline({ values, line }: { values: number[]; line: number | null }) {
  if (values.length < 2) return null;
  const max = Math.max(...values, line ?? 0) || 1;
  return (
    <div className="flex h-8 items-end gap-0.5" aria-label="Últimos jogos">
      {values.map((v, i) => (
        <span
          key={i}
          className={`w-1.5 rounded-sm ${line !== null && v > line ? "bg-positive" : "bg-foreground/25"}`}
          style={{ height: `${Math.max(6, (v / max) * 100)}%` }}
          title={num(v, 0)}
        />
      ))}
    </div>
  );
}

export function FormDots({ form }: { form: boolean[] }) {
  return (
    <span className="inline-flex gap-0.5" aria-label={`Últimos ${form.length}: ${form.filter(Boolean).length} vitórias`}>
      {form.map((win, i) => (
        <span key={i} className={`size-1.5 rounded-full ${win ? "bg-positive" : "bg-negative/70"}`} />
      ))}
    </span>
  );
}
