"use client";

import { useState } from "react";

import { FormDots } from "@/components/charts";
import { Disclaimer, ErrorState, LoadingGrid, PageHeader } from "@/components/common";
import { useApi } from "@/lib/api";
import { num } from "@/lib/format";
import { cn } from "@/lib/utils";

interface TeamRow {
  team: string; record: string; last10: string; home_record: string; away_record: string;
  ortg: number; drtg: number; net: number; net_last10: number; pace: number;
  pts_per_game: number; opp_pts_per_game: number; games: number; form: boolean[];
}

type SortKey = "net" | "ortg" | "drtg" | "pace" | "net_last10";

const COLUMNS: { key: SortKey; label: string; asc?: boolean }[] = [
  { key: "net", label: "Net" }, { key: "ortg", label: "ORtg" }, { key: "drtg", label: "DRtg", asc: true },
  { key: "net_last10", label: "Net últ. 10" }, { key: "pace", label: "Pace" },
];

export default function TeamsPage() {
  const teams = useApi<TeamRow[]>("/api/teams");
  const [sort, setSort] = useState<SortKey>("net");
  const asc = COLUMNS.find((c) => c.key === sort)?.asc;
  const rows = [...(teams.data ?? [])].sort((a, b) => (asc ? a[sort] - b[sort] : b[sort] - a[sort]));

  return (
    <>
      <PageHeader eyebrow="Team Analytics" title="Times da temporada" description="Eficiência por 100 posses e ritmo, calculados do box score. Clique numa coluna para ordenar." />
      {teams.error && <ErrorState error={teams.error} onRetry={teams.reload} />}
      {teams.loading && !teams.data && <LoadingGrid rows={1} />}
      {teams.data && (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="tabular w-full text-sm">
            <thead>
              <tr className="border-b border-border text-xs text-muted-foreground">
                <th className="px-3 py-2 text-left font-medium">#</th>
                <th className="px-3 py-2 text-left font-medium">Time</th>
                <th className="px-3 py-2 text-right font-medium">Campanha</th>
                <th className="px-3 py-2 text-right font-medium">Últ. 10</th>
                {COLUMNS.map((c) => (
                  <th key={c.key} className="px-3 py-2 text-right font-medium" aria-sort={sort === c.key ? (c.asc ? "ascending" : "descending") : "none"}>
                    <button onClick={() => setSort(c.key)} className={cn("hover:text-foreground", sort === c.key && "text-primary")}>{c.label}</button>
                  </th>
                ))}
                <th className="px-3 py-2 text-right font-medium">PTS / Sofridos</th>
                <th className="px-3 py-2 text-right font-medium">Casa · Fora</th>
                <th className="px-3 py-2 text-right font-medium">Forma</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t, i) => (
                <tr key={t.team} className="border-b border-border/60 last:border-0">
                  <td className="px-3 py-2 text-muted-foreground">{i + 1}</td>
                  <td className="px-3 py-2 font-semibold">{t.team}</td>
                  <td className="px-3 py-2 text-right">{t.record}</td>
                  <td className="px-3 py-2 text-right text-muted-foreground">{t.last10}</td>
                  <td className={cn("px-3 py-2 text-right font-semibold", t.net >= 0 ? "text-positive" : "text-negative")}>{num(t.net)}</td>
                  <td className="px-3 py-2 text-right">{num(t.ortg)}</td>
                  <td className="px-3 py-2 text-right">{num(t.drtg)}</td>
                  <td className={cn("px-3 py-2 text-right", t.net_last10 >= 0 ? "text-positive" : "text-negative")}>{num(t.net_last10)}</td>
                  <td className="px-3 py-2 text-right">{num(t.pace)}</td>
                  <td className="px-3 py-2 text-right text-muted-foreground">{num(t.pts_per_game)} / {num(t.opp_pts_per_game)}</td>
                  <td className="px-3 py-2 text-right text-muted-foreground">{t.home_record} · {t.away_record}</td>
                  <td className="px-3 py-2 text-right"><FormDots form={t.form} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Disclaimer />
    </>
  );
}
