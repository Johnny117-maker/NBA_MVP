"use client";

import { useCallback, useEffect, useState } from "react";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Grade =
  | "Excelente oportunidade"
  | "Boa oportunidade"
  | "Oportunidade moderada"
  | "Sem vantagem estatística"
  | "Evitar aposta";

export interface RecentGame {
  date: string;
  opponent: string;
  value: number;
  minutes: number;
  is_home?: number | null;
  fgm?: number | null;
  fga?: number | null;
  fg3m?: number | null;
  fg3a?: number | null;
  ftm?: number | null;
  fta?: number | null;
}

export interface Profile {
  season: string;
  season_games: number;
  season_mean: number | null;
  season_median?: number | null;
  last5: number | null;
  last10: number | null;
  last15: number | null;
  std: number | null;
  consistency: number | null;
  minutes_last10: number | null;
  usage_last10: number | null;
  vs_opponent_mean: number | null;
  vs_opponent_games: number;
  recent: RecentGame[];
}

export interface Card {
  id: string;
  type: "priced" | "reading";
  bet_type: "player" | "game";
  game_key: string;
  matchup: string;
  tipoff: string | null;
  player_id: number | null;
  selection: string;
  team: string | null;
  opponent: string | null;
  market: string;
  market_label: string;
  side: string;
  line: number | null;
  line_source: string;
  odds: number | null;
  bookmaker: string | null;
  quote_updated_at: string | null;
  fair_probability: number | null;
  projection: number | null;
  low: number | null;
  high: number | null;
  difference: number | null;
  probability: number;
  raw_probability?: number;
  calibrated?: boolean;
  push_probability: number;
  implied_probability: number | null;
  edge: number | null;
  expected_value: number | null;
  /** Chance de acerto usada nas indicações: média modelo + mercado sem margem (props) ou só mercado (jogos). */
  hit_probability: number | null;
  top_pick_eligible: boolean;
  /** Uma das até 10 indicações "Maior chance" do dia. */
  top_pick: boolean;
  /** Descreve só o valor (EV); não é a indicação. */
  grade: Grade;
  confidence: "Alta" | "Média" | "Baixa";
  risks: string[];
  reasons: string[];
  expected_minutes: number | null;
  injury_status: string | null;
  rest_days: number | null;
  profile: Profile | null;
  line_movement: {
    first_line: number | null;
    last_line: number | null;
    first_odds: number;
    last_odds: number;
    moved: boolean;
  } | null;
  model?: { source: "ml" | "metodo_atual"; label: string; reliability: string; version?: string; selected?: string };
}

export interface TeamBrief {
  team: string;
  record: string;
  last10: string;
  home_record: string;
  away_record: string;
  ortg: number;
  drtg: number;
  net: number;
  net_last10: number;
  pace: number;
  form: boolean[];
}

export interface GameProjection {
  home_win_probability: number;
  away_win_probability: number;
  home_points: number;
  away_points: number;
  margin: number;
  total: number;
  margin_sigma: number;
  total_sigma: number;
  confidence: string;
  history_age_days: number;
  factors: { name: string; value: number }[];
}

export interface GameRow {
  game_key: string;
  home: string;
  away: string;
  state: string;
  tipoff: string | null;
  home_score: number | null;
  away_score: number | null;
  open_for_bets: boolean;
  projection: GameProjection | null;
  rest: Record<string, number | null>;
  home_team: TeamBrief | null;
  away_team: TeamBrief | null;
  injuries: { player: string; team: string; status: string; injury: string }[];
  head_to_head: { date: string; season: string; home: boolean; pts: number; opp_pts: number; win: boolean }[];
  opportunities: number;
  best_expected_value: number | null;
  avoid_reasons: string[];
  odds_available: boolean;
}

export interface DataStatus {
  odds_available: boolean;
  odds_count: number;
  odds_sources: string[];
  injury_bulletin_ok: boolean;
  injury_updated_at: string | null;
  history_last_game: string | null;
  history_rows: number;
  prop_calibration: { intercept: number; slope: number; n: number; start: string; end: string } | null;
  predictions_saved: boolean;
  engine_ready: boolean;
  min_reading_probability: number;
}

export interface Board {
  day: string;
  generated_at: string;
  games: GameRow[];
  cards: Card[];
  readings: Card[];
  line_alerts: { selection: string; detail: Record<string, unknown> }[];
  data_status: DataStatus;
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    throw new ApiError(`API indisponível em ${API_URL}. Inicie o backend (make api).`, 0);
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : `Erro ${response.status}`;
    throw new ApiError(detail, response.status);
  }
  return body as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown) => request<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
  delete: (path: string) => request<void>(path, { method: "DELETE" }),
};

/** Busca com estados de carregamento e erro; `path` nulo não busca. Mantém o dado anterior durante a recarga. */
export function useApi<T>(path: string | null) {
  const [version, setVersion] = useState(0);
  const key = path ? `${path}#${version}` : null;
  const [state, setState] = useState<{ key: string | null; data: T | null; error: ApiError | null }>({
    key: null,
    data: null,
    error: null,
  });

  useEffect(() => {
    if (!path || !key) return;
    let active = true;
    request<T>(path)
      .then((data) => active && setState({ key, data, error: null }))
      .catch((error: ApiError) => active && setState((s) => ({ key, data: s.data, error })));
    return () => {
      active = false;
    };
  }, [path, key]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { data: state.data, error: state.error, loading: Boolean(key) && state.key !== key, reload };
}
