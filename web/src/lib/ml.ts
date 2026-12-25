export const MARKET_LABEL: Record<string, string> = {
  pts: "Pontos",
  reb: "Rebotes",
  ast: "Assistências",
  pra: "PTS+REB+AST",
  fg3m: "Cestas de 3",
  stl: "Roubos",
  blk: "Tocos",
  tov: "Turnovers",
};

export const MODEL_LABEL: Record<string, string> = {
  media_temporada: "Média da temporada",
  media_recente: "Média dos últimos 10",
  minutos_x_taxa: "Minutos × taxa",
  metodo_atual: "Método atual (produção)",
  linear: "Regressão linear",
  ridge: "Ridge",
  poisson: "Regressão de Poisson",
  random_forest: "Random Forest",
  gradient_boosting: "Gradient Boosting",
  xgboost: "XGBoost",
  ensemble: "Ensemble",
  selected: "Seleção por validação",
};

export interface ErrorMetrics {
  n: number;
  mae: number;
  rmse: number;
  bias: number;
}

export interface ProbabilityMetrics {
  calibrator: string;
  raw: { brier: number; log_loss: number; ece: number };
  calibrated: { brier: number; log_loss: number; ece: number };
  constant: { brier: number; log_loss: number };
  accuracy: number;
  distribution?: { kind: string; shape?: number; scale?: number };
  distribution_scores?: Record<string, number>;
}

export interface FoldSummary {
  fold: string;
  train_rows: number;
  train_period: [string, string];
  validation_period: [string, string];
  test_period: [string, string];
  selected: string;
  ensemble_weights: Record<string, number>;
  test: Record<string, ErrorMetrics>;
  validation_mae: Record<string, number>;
  probability: Record<string, ProbabilityMetrics>;
}

export interface ReliabilityBin {
  bin_low: number;
  bin_high: number;
  predicted: number;
  observed: number;
  n: number;
}

export interface MarketSummary {
  market: string;
  folds: FoldSummary[];
  pooled: Record<string, ErrorMetrics>;
  reliability?: Record<string, ReliabilityBin[]>;
  error_distribution?: { bin: number; candidate: number; current: number }[];
  scatter?: { predicted: number; actual: number }[];
}

export interface Gates {
  test_rows: number;
  folds: number;
  mae_candidate: number;
  mae_current: number;
  improvement: number;
  fold_wins: number;
  mae_difference_ci95: [number, number];
  probability: Record<string, number>;
  selected_by_fold: string[];
  checks: Record<string, boolean>;
  approved: boolean;
}

export interface ModelRow {
  model_id: string;
  market: string;
  version: string;
  status: "candidato" | "producao" | "rejeitado" | "aposentado";
  reason: string;
  at: string;
  gates: Gates | null;
}

export interface ProspectiveMarket {
  market: string;
  settled: number;
  decided: number;
  mae: number | null;
  hit_rate: number | null;
  mean_probability: number | null;
  brier: number | null;
  priced: number;
  roi_flat: number | null;
  source: "ml" | "metodo_atual";
  brier_priced: number | null;
  brier_book: number | null;
  alert: boolean;
  alert_gap: number | null;
  alert_n: number;
}

export interface Performance {
  available: boolean;
  reason?: string;
  created_at: string;
  data: { source: string; rows: number; first_day: string; last_day: string; seasons: number[] };
  features: string[];
  folds: { name: string; start: string; end: string }[];
  markets: MarketSummary[];
  models: ModelRow[];
  timeline: { market: string; month: string; n: number; mae_candidate: number; mae_current: number }[];
  prospective: {
    recorded: number;
    settled: number;
    first_day?: string;
    last_day?: string;
    markets: ProspectiveMarket[];
    shadow: ShadowRow[];
    note?: string;
  };
}

/** Chance alternativa gravada ao lado da servida: só mede, nenhum palpite a usa. */
export interface ShadowRow {
  idea: "motor" | "mistura_mercado";
  market: string;
  n: number;
  games: number;
  log_loss_served: number;
  log_loss_shadow: number;
  difference: number;
  ci95: [number, number];
  verdict: "melhor" | "pior" | "sem_prova";
}

export interface Insight {
  market: string;
  segment: string;
  problem: string;
  n: number;
  games: number;
  bias: number;
  overall_bias: number;
  excess_bias: number;
  excess_bias_ci95: [number, number];
  p_value: number;
  q_value: number;
  segment_mae: number;
  market_mae: number;
  explanation: string;
  action: string;
  pre_game: boolean;
  status: string;
  finding?: string;
  impact?: string;
  correction?: {
    status: string;
    mae_change?: number;
    relative_improvement?: number;
    folds: number;
    folds_improved?: number;
  };
}

export interface ErrorReport {
  available: boolean;
  reason?: string;
  thresholds: { min_rows: number; min_games: number; min_effect: number; alpha: number };
  insights: Insight[];
  segments: Insight[];
  by_player: { market: string; player_name: string; n: number; bias: number; mae: number }[];
  by_opponent: { market: string; opponent: string; n: number; bias: number; mae: number }[];
  drift: { market: string; last_fold: string; last_gain: number; previous_gain: number; degraded: boolean }[];
}
