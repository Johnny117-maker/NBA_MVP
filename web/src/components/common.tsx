"use client";

import { AlertTriangle, CircleCheck, CircleSlash, Database, RefreshCw, Search } from "lucide-react";
import { type ReactNode, useId } from "react";

import type { ApiError, DataStatus } from "@/lib/api";
import { ageLabel, shortDate } from "@/lib/format";
import { cn } from "@/lib/utils";

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow: string;
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="flex flex-col gap-4 border-b border-border pb-6 md:flex-row md:items-end md:justify-between">
      <div className="space-y-1.5">
        <p className="text-xs font-medium tracking-[0.18em] text-primary uppercase">{eyebrow}</p>
        <h1 className="text-2xl font-semibold tracking-tight md:text-3xl">{title}</h1>
        {description && <p className="max-w-2xl text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </header>
  );
}

export function Section({ title, hint, children, className }: { title: string; hint?: string; children: ReactNode; className?: string }) {
  return (
    <section className={cn("space-y-3", className)}>
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-sm font-semibold tracking-wide text-foreground/90 uppercase">{title}</h2>
        {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      </div>
      {children}
    </section>
  );
}

const fold = (text: string) => text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

/** Busca sem acento nem caixa: "jokic" acha "Nikola Jokić". */
export function matchesName(name: string, query: string) {
  return fold(name).includes(fold(query.trim()));
}

export function PlayerSearch({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return (
    <label className="relative text-sm">
      <span className="sr-only">Buscar jogador</span>
      <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Buscar jogador"
        className="w-56 rounded-lg border border-input bg-card py-1.5 pr-3 pl-8 text-sm"
      />
    </label>
  );
}

export function DecimalField({ label, value, error, onChange }: { label: string; value: string; error: string | null; onChange: (value: string) => void }) {
  const id = useId();
  return (
    <div className="flex-1 text-sm">
      <label htmlFor={id} className="text-xs text-muted-foreground">{label}</label>
      <input
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        inputMode="decimal"
        autoComplete="off"
        aria-invalid={Boolean(error)}
        aria-describedby={error ? `${id}-erro` : undefined}
        className="mt-1 w-full rounded-lg border border-input bg-background px-3 py-1.5"
      />
      {error && <p id={`${id}-erro`} className="mt-1 text-xs text-negative">{error}</p>}
    </div>
  );
}

export function StatTile({
  label,
  value,
  detail,
  tone = "default",
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  tone?: "default" | "positive" | "negative" | "muted";
}) {
  return (
    <div className="rounded-xl border border-border bg-card px-4 py-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p
        className={cn(
          "tabular mt-1 text-2xl font-semibold tracking-tight",
          tone === "positive" && "text-positive",
          tone === "negative" && "text-negative",
          tone === "muted" && "text-muted-foreground",
        )}
      >
        {value}
      </p>
      {detail && <p className="mt-0.5 text-xs text-muted-foreground">{detail}</p>}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border px-6 py-10 text-center">
      <CircleSlash className="size-6 text-muted-foreground" aria-hidden />
      <p className="font-medium">{title}</p>
      {children && <div className="max-w-md text-sm text-muted-foreground">{children}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: ApiError | Error; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-start gap-3 rounded-xl border border-negative/40 bg-negative/10 px-4 py-3 text-sm">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-negative" aria-hidden />
      <div className="flex-1">
        <p className="font-medium">Não foi possível carregar os dados</p>
        <p className="text-muted-foreground">{error.message}</p>
      </div>
      {onRetry && (
        <button onClick={onRetry} className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
          <RefreshCw className="size-3" aria-hidden /> Tentar de novo
        </button>
      )}
    </div>
  );
}

export function LoadingGrid({ rows = 3, className }: { rows?: number; className?: string }) {
  return (
    <div className={cn("grid gap-3 md:grid-cols-2 xl:grid-cols-3", className)} aria-busy="true" aria-label="Carregando">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-40 animate-pulse rounded-xl border border-border bg-card" />
      ))}
    </div>
  );
}

/** Origem e frescor dos dados: odds, boletim de lesões e histórico. Nada é apresentado como confirmado sem fonte. */
export function DataStatusBar({ status }: { status: DataStatus }) {
  const items = [
    {
      ok: status.odds_available,
      label: status.odds_available ? `${status.odds_count} cotações reais` : "Odds indisponíveis",
      detail: status.odds_available ? (status.odds_sources ?? ["The Odds API"]).join(" + ") : "Sem chave ou sem consulta hoje: EV não calculado",
    },
    {
      ok: status.injury_bulletin_ok,
      label: status.injury_bulletin_ok ? "Boletim de lesões" : "Boletim de lesões indisponível",
      detail: status.injury_bulletin_ok ? ageLabel(status.injury_updated_at) : "Sem indicações de jogador; nenhum palpite passa de 'moderado'",
    },
    {
      ok: Boolean(status.history_last_game),
      label: "Histórico",
      detail: status.history_last_game ? `último jogo ${shortDate(status.history_last_game)}` : "vazio",
    },
    {
      ok: Boolean(status.prop_calibration),
      label: "Probabilidades calibradas",
      detail: status.prop_calibration
        ? `${status.prop_calibration.n.toLocaleString("pt-BR")} previsões, ${shortDate(status.prop_calibration.start)}–${shortDate(status.prop_calibration.end)}`
        : "sem calibração: amostra curta",
    },
    ...(status.predictions_saved
      ? []
      : [{ ok: false, label: "Previsões não gravadas", detail: "banco ocupado; nova tentativa na próxima atualização" }]),
    ...(status.engine_ready
      ? []
      : [{ ok: false, label: "Motor de hoje ainda não terminou", detail: "as indicações aparecem quando ele acabar; atualize a página em alguns minutos" }]),
  ];
  return (
    <div className="flex flex-wrap gap-2 text-xs">
      {items.map((item) => (
        <span
          key={item.label}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1",
            item.ok ? "border-border bg-card" : "border-grade-moderate/40 bg-grade-moderate/10",
          )}
        >
          {item.ok ? (
            <CircleCheck className="size-3.5 text-positive" aria-hidden />
          ) : (
            <Database className="size-3.5 text-grade-moderate" aria-hidden />
          )}
          <span className="font-medium">{item.label}</span>
          <span className="text-muted-foreground">· {item.detail}</span>
        </span>
      ))}
    </div>
  );
}

export function Disclaimer() {
  return (
    <p className="text-xs text-muted-foreground">
      Probabilidades experimentais, calibradas com dados passados. Não são recomendação de aposta. Confiança
      estatística mede a solidez da estimativa, não a chance de acerto.
    </p>
  );
}
