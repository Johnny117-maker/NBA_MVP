"use client";

import { Search } from "lucide-react";
import { useDeferredValue, useState } from "react";

import { Disclaimer, EmptyState, ErrorState, PageHeader } from "@/components/common";
import { PlayerDetailPanel } from "@/components/player-detail";
import { useApi } from "@/lib/api";
import { cn } from "@/lib/utils";

interface PlayerRow { player_id: number; player_name: string; team: string; games: number }

export default function PlayersPage() {
  const [query, setQuery] = useState("");
  const deferred = useDeferredValue(query.trim());
  const [selected, setSelected] = useState<number | null>(null);
  const players = useApi<PlayerRow[]>(`/api/players?q=${encodeURIComponent(deferred)}&limit=40`);

  return (
    <>
      <PageHeader eyebrow="Player Explorer" title="Explorar jogadores" description="Histórico, consistência e projeção calibrada em qualquer um dos 11 mercados." />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <div className="space-y-2">
          <label className="relative block">
            <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Buscar jogador" aria-label="Buscar jogador"
              className="w-full rounded-lg border border-input bg-card py-2 pr-3 pl-9 text-sm" />
          </label>
          {players.error && <ErrorState error={players.error} onRetry={players.reload} />}
          <ul className="max-h-[70vh] divide-y divide-border overflow-y-auto rounded-xl border border-border bg-card">
            {players.data?.map((p) => (
              <li key={p.player_id}>
                <button onClick={() => setSelected(p.player_id)}
                  className={cn("flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-accent/40", selected === p.player_id && "bg-accent/60")}>
                  <span>{p.player_name}</span>
                  <span className="tabular text-xs text-muted-foreground">{p.team} · {p.games} j</span>
                </button>
              </li>
            ))}
            {players.data?.length === 0 && <li className="px-3 py-2 text-sm text-muted-foreground">Nenhum jogador encontrado.</li>}
          </ul>
        </div>
        {selected ? <PlayerDetailPanel key={selected} playerId={selected} /> : <EmptyState title="Escolha um jogador na lista" />}
      </div>
      <Disclaimer />
    </>
  );
}
