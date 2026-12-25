"use client";

import { signed } from "@/lib/format";
import { cn } from "@/lib/utils";

export interface GameFilterState {
  venue: string;
  versus: string;
  rest: string;
  minMinutes: string;
  without: number[];
  seasons: string;
}

export interface FilterOptions {
  opponents: string[];
  /** Todos os times da liga, menos o do jogador. */
  teams: string[];
  /** Temporadas anteriores disponíveis neste computador. */
  past_seasons: number;
  teammates: { player_id: number; player_name: string; missed: number; minutes: number }[];
}

export const NO_FILTERS: GameFilterState = { venue: "", versus: "", rest: "", minMinutes: "", without: [], seasons: "" };

const SMALL_SAMPLE = 10;

/** Trecho de query dos filtros ativos ("" quando não há nenhum). */
export function filterQuery(f: GameFilterState): string {
  const params = new URLSearchParams();
  if (f.venue) params.set("venue", f.venue);
  if (f.versus) params.set("versus", f.versus);
  if (f.rest) params.set("rest", f.rest);
  if (f.minMinutes) params.set("min_minutes", f.minMinutes);
  for (const id of f.without) params.append("without", String(id));
  if (f.seasons) params.set("seasons", f.seasons);
  const text = params.toString();
  return text && `&${text}`;
}

export function GameFilters({
  value,
  onChange,
  options,
  opponentToday,
  games,
  filteredMean,
  seasonMean,
}: {
  value: GameFilterState;
  onChange: (next: GameFilterState) => void;
  options: FilterOptions;
  opponentToday: string | null;
  games: number;
  filteredMean: number | null;
  seasonMean: number | null;
}) {
  const active = filterQuery(value) !== "";
  const set = (patch: Partial<GameFilterState>) => onChange({ ...value, ...patch });
  const select = "rounded-lg border border-input bg-background px-2.5 py-1.5 text-sm";
  return (
    <fieldset className="space-y-3 rounded-lg border border-border p-3">
      <legend className="px-1 text-sm font-semibold">Recortar jogos</legend>
      <div className="flex flex-wrap gap-2">
        {options.past_seasons > 0 && (
          <select aria-label="Temporadas" value={value.seasons} onChange={(e) => set({ seasons: e.target.value })} className={select}>
            <option value="">Temporada atual</option>
            {Array.from({ length: options.past_seasons }, (_, i) => i + 2).map((n) => (
              <option key={n} value={n}>
                Últimas {n} temporadas
              </option>
            ))}
          </select>
        )}
        <select aria-label="Mando" value={value.venue} onChange={(e) => set({ venue: e.target.value })} className={select}>
          <option value="">Casa e fora</option>
          <option value="home">Em casa</option>
          <option value="away">Fora</option>
        </select>
        <select aria-label="Adversário" value={value.versus} onChange={(e) => set({ versus: e.target.value })} className={select}>
          <option value="">Todos os adversários</option>
          {options.opponents.map((team) => (
            <option key={team} value={team}>
              Contra {team}
              {team === opponentToday ? " (hoje)" : ""}
            </option>
          ))}
        </select>
        <select aria-label="Descanso" value={value.rest} onChange={(e) => set({ rest: e.target.value })} className={select}>
          <option value="">Qualquer descanso</option>
          <option value="b2b">Dias seguidos</option>
          <option value="1">1 dia de descanso</option>
          <option value="2+">2 dias ou mais</option>
        </select>
        <select aria-label="Minutos mínimos" value={value.minMinutes} onChange={(e) => set({ minMinutes: e.target.value })} className={select}>
          <option value="">Quaisquer minutos</option>
          {[15, 20, 25, 30, 35].map((m) => (
            <option key={m} value={m}>
              {m}+ minutos
            </option>
          ))}
        </select>
        {active && (
          <button type="button" onClick={() => onChange(NO_FILTERS)} className="px-2 text-sm text-primary hover:underline">
            Limpar
          </button>
        )}
      </div>
      {options.teammates.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Sem o companheiro">
          <span className="text-xs text-muted-foreground">Quando não jogou:</span>
          {options.teammates.map((t) => {
            const on = value.without.includes(t.player_id);
            return (
              <button
                key={t.player_id}
                type="button"
                aria-pressed={on}
                onClick={() => set({ without: on ? value.without.filter((id) => id !== t.player_id) : [...value.without, t.player_id] })}
                className={cn(
                  "rounded-full border px-2.5 py-1 text-xs transition-colors",
                  on ? "border-primary bg-primary/10" : "border-border hover:bg-accent/40",
                )}
              >
                {t.player_name} <span className="text-muted-foreground">{t.missed} j</span>
              </button>
            );
          })}
        </div>
      )}
      {active && (
        <p className="text-xs text-muted-foreground" role="status">
          {games} {games === 1 ? "jogo" : "jogos"} no recorte
          {filteredMean != null && seasonMean != null && ` · média ${signed(filteredMean - seasonMean)} em relação à temporada atual`}
          {games > 0 && games < SMALL_SAMPLE && " · amostra pequena, leia com cautela"}
          {value.seasons && " · temporadas anteriores incluem playoffs"}. A projeção acima não muda com o recorte.
        </p>
      )}
    </fieldset>
  );
}
