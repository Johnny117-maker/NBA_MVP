"use client";

import { Fragment } from "react";
import { Bar, BarChart, Cell, LabelList, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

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

const sideColor = (value: number, line: number | null) =>
  line === null ? "var(--chart-1)" : value > line ? "var(--positive)" : value < line ? "var(--negative)" : "var(--chart-5)";

function GameTooltip({ active, payload, line }: { active?: boolean; payload?: { payload: RecentGame }[]; line: number | null }) {
  const g = payload?.[0]?.payload;
  if (!active || !g) return null;
  const side = line === null ? null : g.value > line ? "Over" : g.value < line ? "Under" : "Push";
  const shooting = (
    [
      ["Arremessos", g.fgm, g.fga],
      ["De três", g.fg3m, g.fg3a],
      ["Lances livres", g.ftm, g.fta],
    ] as const
  ).filter(([, made, att]) => made != null && att != null);
  return (
    <div className="min-w-44 rounded-lg border border-border bg-popover p-2.5 text-xs shadow-lg">
      <p className="mb-1.5 flex justify-between gap-3 font-medium">
        <span>
          {g.date.split("-").reverse().join("/")} {g.is_home == null ? "vs" : g.is_home ? "vs" : "@"} {g.opponent}
        </span>
        {side && (
          <span className={side === "Over" ? "text-positive" : side === "Under" ? "text-negative" : "text-muted-foreground"}>{side}</span>
        )}
      </p>
      <dl className="tabular grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5">
        <dt className="text-muted-foreground">Resultado</dt>
        <dd className="text-right font-semibold">{num(g.value, 0)}</dd>
        {line !== null && (
          <>
            <dt className="text-muted-foreground">Diferença p/ linha</dt>
            <dd className="text-right">{signed(g.value - line)}</dd>
          </>
        )}
        <dt className="text-muted-foreground">Minutos</dt>
        <dd className="text-right">{num(g.minutes, 0)}</dd>
        {shooting.map(([label, made, att]) => (
          <Fragment key={label}>
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="text-right">
              {made}/{att}
            </dd>
          </Fragment>
        ))}
      </dl>
    </div>
  );
}

/**
 * Game log do jogador contra a linha: verde Over, vermelho Under, cinza Push (linha inteira).
 * Média e mediana são das partidas exibidas: resultado observado, não projeção.
 */
export function HistoryVsLine({
  games,
  line,
  height = 180,
  mean,
  median,
}: {
  games: RecentGame[];
  line: number | null;
  height?: number;
  mean?: number | null;
  median?: number | null;
}) {
  if (!games.length) return null;
  const many = games.length > 20;
  return (
    <div className="w-full">
      {(mean != null || median != null) && (
        <p className="tabular flex flex-wrap justify-end gap-x-4 text-xs text-muted-foreground">
          {mean != null && <span className="text-chart-1">— Média {num(mean)}</span>}
          {median != null && <span className="text-chart-3">··· Mediana {num(median)}</span>}
          {line !== null && <span className="text-foreground">- - Linha {num(line)}</span>}
        </p>
      )}
      <div style={{ height }} className="w-full" role="img" aria-label={`${games.length} jogos contra a linha ${line ?? "—"}`}>
        <ResponsiveContainer>
          <BarChart data={games} margin={{ top: 16, right: 8, bottom: 0, left: -18 }}>
            <XAxis
              dataKey="date"
              interval="preserveStartEnd"
              minTickGap={2}
              tickFormatter={shortDate}
              height={34}
              tickLine={false}
              axisLine={false}
              tick={({ x, y, payload }: { x: number | string; y: number | string; payload: { value: string } }) => {
                // Com ticks pulados o índice é da lista visível: localizar o jogo pela data.
                const g = games.find((game) => game.date === payload.value);
                if (!g) return <g />;
                return (
                  <text x={x} y={Number(y) + 10} textAnchor="middle" fontSize={10} fill="var(--muted-foreground)">
                    <tspan x={x}>{shortDate(g.date)}</tspan>
                    {!many && <tspan x={x} dy={12}>{g.opponent}</tspan>}
                  </text>
                );
              }}
            />
            <YAxis tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} tickLine={false} axisLine={false} width={40} />
            <Tooltip cursor={{ fill: "var(--accent)" }} content={<GameTooltip line={line} />} />
            <Bar dataKey="value" radius={[3, 3, 0, 0]}>
              {games.map((g) => (
                <Cell key={g.date} fill={sideColor(g.value, line)} />
              ))}
              {!many && <LabelList dataKey="value" position="top" fontSize={10} fill="var(--foreground)" />}
            </Bar>
            {mean != null && <ReferenceLine y={mean} stroke="var(--chart-1)" strokeOpacity={0.7} />}
            {median != null && <ReferenceLine y={median} stroke="var(--chart-3)" strokeOpacity={0.7} strokeDasharray="2 3" />}
            {line !== null && (
              <ReferenceLine y={line} stroke="var(--foreground)" strokeDasharray="4 3" label={{ value: `Linha ${num(line)}`, fill: "var(--foreground)", fontSize: 10, position: "insideTopRight" }} />
            )}
          </BarChart>
        </ResponsiveContainer>
      </div>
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
