"use client";

import { AlertTriangle, Check, ClipboardList, Clock, Layers, Plus, Target } from "lucide-react";
import { useState } from "react";

import { LineVsProjection, Sparkline } from "@/components/charts";
import { ConfidenceBadge, GRADE_STYLE, GradeBadge } from "@/components/grade";
import { api, type ApiError, type Card } from "@/lib/api";
import { ageLabel, num, pct, pp, signedPct, tipoff } from "@/lib/format";
import { useParlay } from "@/lib/parlay-store";
import { cn } from "@/lib/utils";

export function Metric({ label, value, tone, hint }: { label: string; value: string; tone?: "positive" | "negative"; hint?: string }) {
  return (
    <div title={hint}>
      <p className="text-[11px] text-muted-foreground">{label}</p>
      <p className={cn("tabular text-base font-semibold", tone === "positive" && "text-positive", tone === "negative" && "text-negative")}>{value}</p>
    </div>
  );
}

function RegisterBet({ card, onDone }: { card: Card; onDone: () => void }) {
  const [kind, setKind] = useState<"simulado" | "nao_apostado" | "apostado">("simulado");
  const [stake, setStake] = useState("1");
  const [odds, setOdds] = useState(card.odds ? String(card.odds) : "");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // Tipo que a API recusou por já estar registrado: o próximo clique confirma a repetição.
  const [repeatedKind, setRepeatedKind] = useState<string | null>(null);
  const submit = async () => {
    setSaving(true);
    setError(null);
    try {
      await api.post("/api/bets", {
        card_id: card.id,
        kind,
        stake: Number(stake.replace(",", ".")),
        odds: odds ? Number(odds.replace(",", ".")) : null,
        repeat: repeatedKind === kind,
      });
      onDone();
    } catch (err) {
      setError((err as ApiError).message);
      if ((err as ApiError).status === 409) setRepeatedKind(kind);
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="space-y-2 rounded-lg border border-border bg-background/60 p-3 text-xs">
      <div className="flex gap-1" role="radiogroup" aria-label="Tipo de registro">
        {(
          [
            ["simulado", "Simulado"],
            ["nao_apostado", "Não apostado"],
            ["apostado", "Apostado"],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            role="radio"
            aria-checked={kind === value}
            onClick={() => setKind(value)}
            className={cn("flex-1 rounded-md border px-2 py-1", kind === value ? "border-primary bg-primary/15 text-primary" : "border-border")}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="flex gap-2">
        <label className="flex-1">
          <span className="text-muted-foreground">Unidades</span>
          <input value={stake} onChange={(e) => setStake(e.target.value)} inputMode="decimal" className="mt-0.5 w-full rounded-md border border-input bg-transparent px-2 py-1" />
        </label>
        <label className="flex-1">
          <span className="text-muted-foreground">Odd obtida {card.odds ? "" : "(obrigatória se apostado)"}</span>
          <input value={odds} onChange={(e) => setOdds(e.target.value)} inputMode="decimal" placeholder="ex.: 1,90" className="mt-0.5 w-full rounded-md border border-input bg-transparent px-2 py-1" />
        </label>
      </div>
      {error && <p className="text-negative">{error}</p>}
      <button onClick={submit} disabled={saving} className="w-full rounded-md bg-primary px-2 py-1.5 font-medium text-primary-foreground disabled:opacity-60">
        {saving ? "Salvando…" : repeatedKind === kind ? "Registrar mesmo assim" : "Registrar no Bet Tracker"}
      </button>
    </div>
  );
}

export function OpportunityCard({ card, compact = false }: { card: Card; compact?: boolean }) {
  const { ids, toggle } = useParlay();
  const [registering, setRegistering] = useState(false);
  const [registered, setRegistered] = useState(false);
  const inParlay = ids.includes(card.id);
  const priced = card.type === "priced";
  const profile = card.profile;
  const style = GRADE_STYLE[card.grade];
  const evTone = card.expected_value === null ? undefined : card.expected_value > 0 ? "positive" : "negative";

  return (
    <article className={cn("flex flex-col gap-4 rounded-xl border bg-card p-4 transition-colors hover:border-foreground/20", card.top_pick ? "border-primary/60" : style.ring)}>
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          {card.top_pick && (
            <p className="mb-1 inline-flex items-center gap-1 rounded-full border border-primary/50 bg-primary/15 px-2 py-0.5 text-[11px] font-semibold text-primary">
              <Target className="size-3" aria-hidden /> Maior chance
            </p>
          )}
          <p className="text-[11px] font-medium tracking-wider text-muted-foreground uppercase">
            {card.market_label} · {card.matchup}
          </p>
          <h3 className="truncate text-lg font-semibold">{card.selection}</h3>
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <Clock className="size-3" aria-hidden /> {tipoff(card.tipoff)}
          </p>
        </div>
        <div className="text-right">
          <p className="tabular text-xl font-semibold">
            {card.side === "win" ? "Vence" : card.side === "cover" ? `Handicap ${num(card.line)}` : `${card.side} ${num(card.line)}`}
          </p>
          {priced ? (
            <p className="text-xs text-muted-foreground">
              @ <strong className="text-foreground">{num(card.odds, 2)}</strong> · {card.bookmaker}
            </p>
          ) : (
            <p className="text-xs font-medium text-grade-moderate">Odd indisponível</p>
          )}
        </div>
      </header>

      {card.projection !== null && card.line !== null && card.bet_type === "player" && (
        <LineVsProjection line={card.line} projection={card.projection} low={card.low} high={card.high} probability={card.probability} />
      )}
      {card.bet_type === "game" && card.projection !== null && (
        <p className="text-xs text-muted-foreground">
          Projeção do modelo: {card.market === "total" ? `total de ${num(card.projection)} pontos` : `margem de ${num(card.projection)} para ${card.team}`}
        </p>
      )}

      {card.hit_probability != null && (
        <p
          className="-mb-2 flex items-baseline justify-between gap-2 text-sm"
          title={card.bet_type === "player" ? "Média da probabilidade do modelo com a do mercado sem margem" : "Probabilidade do mercado sem margem"}
        >
          <span className="text-muted-foreground">
            Chance de acerto
            {card.implied_probability != null && <span className="text-xs"> · empata com {pct(card.implied_probability)}</span>}
          </span>
          <strong className="tabular text-2xl font-semibold">{pct(card.hit_probability)}</strong>
        </p>
      )}
      <div className="grid grid-cols-4 gap-2 rounded-lg bg-background/50 p-3">
        <Metric
          label="Prob. estimada"
          value={pct(card.probability)}
          hint={card.model?.source === "ml" ? "Calibrada na validação do modelo aprendido" : card.calibrated ? `Calibrada. Bruta do modelo: ${pct(card.raw_probability)}` : "Sem calibração disponível"}
        />
        <Metric label="Prob. implícita" value={pct(card.implied_probability)} hint="1 ÷ odd (inclui a margem da casa): o acerto necessário para empatar nesta odd" />
        <Metric label="Edge" value={pp(card.edge)} tone={card.edge === null ? undefined : card.edge > 0 ? "positive" : "negative"} />
        <Metric label="EV (valor)" value={signedPct(card.expected_value)} tone={evTone} hint="Informação de valor, não de chance: retorno esperado por unidade, p × odd − 1" />
      </div>
      {card.model && card.bet_type === "player" && (
        <p className="-mt-2 text-xs text-muted-foreground" title={card.model.version}>
          <span className={cn("font-medium", card.model.source === "ml" ? "text-positive" : "text-foreground")}>{card.model.label}</span>
          {" · "}
          {card.model.reliability}
        </p>
      )}
      {!priced && (
        <p className="-mt-2 text-xs text-muted-foreground">
          Leitura estatística contra a linha de referência da plataforma. Sem odd real, EV e edge não são calculados.
        </p>
      )}

      {profile && !compact && (
        <div className="flex items-end justify-between gap-3">
          <dl className="tabular grid grid-cols-4 gap-x-3 gap-y-1 text-xs">
            {(
              [
                ["Temporada", profile.season_mean],
                ["Últ. 5", profile.last5],
                ["Últ. 10", profile.last10],
                [card.opponent ? `vs ${card.opponent}` : "vs adv.", profile.vs_opponent_mean],
              ] as const
            ).map(([label, value]) => (
              <div key={label}>
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="font-medium">{num(value)}</dd>
              </div>
            ))}
            <div>
              <dt className="text-muted-foreground">Minutos</dt>
              <dd className="font-medium">{num(card.expected_minutes, 0)}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Uso</dt>
              <dd className="font-medium">{profile.usage_last10 ? `${num(profile.usage_last10, 0)}%` : "—"}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Desvio</dt>
              <dd className="font-medium">{num(profile.std)}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Jogos</dt>
              <dd className="font-medium">{profile.season_games}</dd>
            </div>
          </dl>
          <Sparkline values={profile.recent.slice(-10).map((g) => g.value)} line={card.line} />
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
        <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
          Valor: <GradeBadge grade={card.grade} />
        </span>
        <ConfidenceBadge level={card.confidence} />
      </div>
      {(card.risks.length > 0 || card.reasons.length > 0) && (
        <ul className="space-y-1 text-xs">
          {card.reasons.map((reason) => (
            <li key={reason} className="flex gap-1.5 text-muted-foreground">
              <Check className="mt-0.5 size-3 shrink-0" aria-hidden /> {reason}
            </li>
          ))}
          {card.risks.map((risk) => (
            <li key={risk} className="flex gap-1.5 text-grade-moderate">
              <AlertTriangle className="mt-0.5 size-3 shrink-0" aria-hidden /> {risk}
            </li>
          ))}
        </ul>
      )}
      {priced && card.quote_updated_at && <p className="text-[11px] text-muted-foreground">Odd consultada {ageLabel(card.quote_updated_at)}</p>}

      <div className="mt-auto flex gap-2">
        <button
          onClick={() => toggle(card.id)}
          className={cn(
            "inline-flex flex-1 items-center justify-center gap-1.5 rounded-md border px-3 py-1.5 text-xs font-medium",
            inParlay ? "border-primary bg-primary/15 text-primary" : "border-border hover:bg-accent",
          )}
        >
          {inParlay ? <Layers className="size-3.5" aria-hidden /> : <Plus className="size-3.5" aria-hidden />}
          {inParlay ? "Na múltipla" : "Adicionar à múltipla"}
        </button>
        <button
          onClick={() => setRegistering((v) => !v)}
          disabled={registered}
          className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-xs font-medium hover:bg-accent disabled:opacity-60"
        >
          <ClipboardList className="size-3.5" aria-hidden /> {registered ? "Registrado" : "Registrar"}
        </button>
      </div>
      {registering && !registered && (
        <RegisterBet
          card={card}
          onDone={() => {
            setRegistered(true);
            setRegistering(false);
          }}
        />
      )}
    </article>
  );
}
