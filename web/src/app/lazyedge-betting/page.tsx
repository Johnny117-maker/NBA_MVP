"use client";

import { BadgeCheck, Target } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { LineVsProjection, Sparkline } from "@/components/charts";
import { Disclaimer, EmptyState, ErrorState, LoadingGrid, matchesName, PageHeader, PlayerSearch, Section, StatTile } from "@/components/common";
import { Breakdown, card, type ExternalPick, Heads, PickRows, type Row, Status, tone } from "@/components/external-source";
import { Metric } from "@/components/opportunity-card";
import { Chips, dateInput, GROUPS, SIDES } from "@/components/pick-filter";
import { type Profile, useApi } from "@/lib/api";
import { dateTime, money, num, pct, pp, shortDate, signedPct } from "@/lib/format";
import { cn } from "@/lib/utils";

/** Palpite que cumpriu a regra de aposta, como estava na primeira vez: `odds` é a da casa naquela hora. */
interface RulePick extends ExternalPick { bookmaker: string; odds_at: string | null }
interface Pick extends ExternalPick {
  top_pick: boolean;
  rule?: RulePick | null;
  /** Posição na lista das melhores do dia, por ordem; `null` fora dela. */
  best?: { [order: string]: number } | null;
  /** Chance corrigida pelo preço e pelos acertos passados. */
  real_chance?: number | null;
  /** Só no jogo grátis do dia: os arquivos dos outros jogos trazem apenas linha, chance e preço. */
  projection?: number | null; minutes?: number | null; as_of?: string | null;
  /** O mesmo prop na nossa consulta de odds; `probability` é a do nosso motor. */
  house: { odds: number; bookmaker: string | null; probability: number } | null;
  profile: Profile | null;
}
type TrackRecord = Row & { days: number; said: number | null; ci95: [number, number] | null };
interface Report {
  error: string | null; day: string; today: string; first: string | null; exchange_fee: number; cards: Pick[];
  indicated: TrackRecord;
  /** Ausentes se a API aberta for mais antiga que a tela. */
  best?: { key: string; label: string; rows: TrackRecord[] }[];
  rule?: TrackRecord & { chance: number; odds: number; first: string; picks: RulePick[] };
  tables: { title: string; rows: Row[] }[];
}

const MARKETS = [["Pontos", "Pontos"], ["Rebotes", "Rebotes"], ["Assistências", "Assistências"], ["Cestas de 3", "Cestas de 3"]] as const;
const signTone = (value: number | null) => (value == null ? undefined : value >= 0 ? "positive" : "negative");

const FEW = 30; // com menos que isso, a margem de erro não diz nada
const ORDER_HINTS: { [order: string]: string } = {
  balance: "Primeiro as de maior chance segundo o LazyEdge",
  hit: "Primeiro as de maior chance corrigida: as que mais acertam, com odd menor",
  edge: "Primeiro as de maior vantagem sobre o preço: pagam mais por acerto, mas erram mais, e no passado lucraram menos que as outras duas ordens",
};
const recentHits = (pick: Pick) => {
  const recent = pick.profile?.recent ?? [], line = pick.line ?? 0;
  return `${recent.filter((g) => (pick.side === "Over" ? g.value > line : g.value < line)).length}/${recent.length}`;
};

function BestTable({ picks, order, fee }: { picks: Pick[]; order: string; fee: number }) {
  const cell = "px-3 py-2 text-right";
  return (
    <div className={card}>
      <table className="tabular w-full text-sm">
        <Heads labels={["Palpite", "Chance corrigida", "Ele diz", "Empata com", "Odd", "Retorno com a taxa", "Nas casas", "Bateu", "Resultado"]} />
        <tbody>
          {picks.map((p) => {
            const back = p.odds && p.real_chance != null ? p.real_chance * p.odds - 1 - fee * (1 - 1 / p.odds) : null;
            return (
              <tr key={`${p.selection}|${p.market}|${p.side}|${p.line}`} className="border-b border-border/60 last:border-0">
                <td className="px-3 py-2">
                  <span className="mr-2 inline-block w-5 text-right text-xs text-muted-foreground">{p.best?.[order]}</span>
                  <span className="font-medium">{p.selection}</span>{" "}
                  <span className="text-xs text-muted-foreground">{p.market} {p.side} {num(p.line)} · {p.matchup}</span>
                </td>
                <td className={cn(cell, "font-semibold")}>{pct(p.real_chance)}</td>
                <td className={cn(cell, "text-muted-foreground")}>{pct(p.probability)}</td>
                <td className={cn(cell, "text-muted-foreground")}>{pct(p.odds ? 1 / p.odds : null)}</td>
                <td className={cell}>{num(p.odds, 2)}</td>
                <td className={cn(cell, back != null && tone(back))}>{signedPct(back)}</td>
                <td className={cell} title={p.house?.bookmaker ?? undefined}>{num(p.house?.odds, 2)}</td>
                <td className={cell}>{p.profile ? recentHits(p) : "—"}</td>
                <td className={cell}><Status value={p.status} />{p.profit != null && p.status !== "pendente" && <span className={cn("ml-2", tone(p.profit))}>{money(p.profit)}</span>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function PickCard({ pick, fee, minOdds }: { pick: Pick; fee: number; minOdds?: number }) {
  const chance = pick.probability ?? 0;
  const price = pick.odds ? 1 / pick.odds : null;
  const ev = pick.odds ? chance * pick.odds - 1 : null;
  const recent = pick.profile?.recent ?? [];
  const houseEv = pick.house && chance * pick.house.odds - 1;
  return (
    <article className={cn("flex flex-col gap-4 rounded-xl border bg-card p-4", pick.top_pick ? "border-primary/60" : "border-border")}>
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          {pick.rule && (
            <p className="mr-1 mb-1 inline-flex items-center gap-1 rounded-full border border-positive/50 bg-positive/15 px-2 py-0.5 text-[11px] font-semibold text-positive">
              <BadgeCheck className="size-3" aria-hidden /> Cumpre a regra
            </p>
          )}
          {pick.top_pick && (
            <p className="mb-1 inline-flex items-center gap-1 rounded-full border border-primary/50 bg-primary/15 px-2 py-0.5 text-[11px] font-semibold text-primary">
              <Target className="size-3" aria-hidden /> Maior chance
            </p>
          )}
          <p className="text-[11px] font-medium tracking-wider text-muted-foreground uppercase">{pick.market} · {pick.matchup}</p>
          <h3 className="truncate text-lg font-semibold">{pick.selection}</h3>
          <p className="text-xs text-muted-foreground">Grupo: {pick.group}</p>
        </div>
        <div className="shrink-0 text-right">
          <p className="tabular text-xl font-semibold">{pick.side} {num(pick.line)}</p>
          <p className="text-xs text-muted-foreground">@ <strong className="text-foreground">{num(pick.odds, 2)}</strong></p>
        </div>
      </header>

      {pick.projection != null && pick.line != null && <LineVsProjection line={pick.line} projection={pick.projection} low={null} high={null} probability={chance} />}

      <p className="-mb-2 flex items-baseline justify-between gap-2 text-sm">
        <span className="text-muted-foreground">Chance{price != null && <span className="text-xs"> · empata com {pct(price)}</span>}</span>
        <strong className="tabular text-2xl font-semibold">{pct(chance)}</strong>
      </p>
      <div className="grid grid-cols-3 gap-2 rounded-lg bg-background/50 p-3">
        <Metric label="Edge" value={pp(price != null ? chance - price : null)} tone={signTone(price != null ? chance - price : null)} hint="Chance do LazyEdge menos o acerto que empata" />
        <Metric label="EV (valor)" value={signedPct(ev)} tone={signTone(ev)} hint="Retorno esperado por unidade se a chance do LazyEdge estiver certa" />
        <Metric label="EV com a taxa" value={signedPct(ev != null && price != null ? ev - fee * (1 - price) : null)} tone={signTone(ev != null && price != null ? ev - fee * (1 - price) : null)} hint="Desconta a taxa do mercado de previsão" />
      </div>
      {pick.rule && (
        <p className="-mt-2 text-xs">
          Regra: <strong>{num(pick.rule.odds, 2)}</strong> na {pick.rule.bookmaker}{pick.rule.odds_at && `, odd de ${dateTime(pick.rule.odds_at)}`}.
          {pick.status === "pendente" && ` Só vale se a odd ainda for ${num(minOdds, 2)} ou mais.`}
        </p>
      )}
      {pick.house && (
        <p className="-mt-2 text-xs text-muted-foreground">
          Nas casas: <strong className="text-foreground">{num(pick.house.odds, 2)}</strong> ({pick.house.bookmaker}), EV{" "}
          <span className={(houseEv ?? 0) >= 0 ? "text-positive" : "text-negative"}>{signedPct(houseEv)}</span> pela chance do LazyEdge · nosso motor dá {pct(pick.house.probability)}
        </p>
      )}

      {pick.profile && (
        <div className="mt-auto flex items-end justify-between gap-3">
          <dl className="tabular flex gap-x-4 text-xs">
            {([
              ["Temporada", num(pick.profile.season_mean)],
              ["Últ. 5", num(pick.profile.last5)],
              ["Bateu", recentHits(pick)],
              ["Minutos", num(pick.minutes ?? pick.profile.minutes_last10, 0)],
            ] as const).map(([label, value]) => (
              <div key={label} title={label === "Bateu" ? "Vezes em que este palpite teria acertado nos últimos jogos" : undefined}>
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="font-medium">{value}</dd>
              </div>
            ))}
          </dl>
          <Sparkline values={recent.map((g) => g.value)} line={pick.line} />
        </div>
      )}
      <p className="border-t border-border pt-3 text-xs text-muted-foreground">
        {pick.status === "pendente"
          ? pick.as_of ? `Número de ${dateTime(pick.as_of)} (Brasília)` : "Ainda sem resultado"
          : <><Status value={pick.status} />{pick.value != null && ` · fez ${num(pick.value, 0)}`} · lucro {money(pick.profit)}</>}
      </p>
    </article>
  );
}

// Cada ordem tem as suas 50: num dia cheio, um palpite pode estar numa e não em outra.
const inView = (p: Pick, view: string, order: string) => (view === "best" ? !!p.best?.[order] : view === "top" ? p.top_pick : view === "rule" ? !!p.rule : p.group === view);

export default function LazyEdgeBettingPage() {
  const [day, setDay] = useState("");
  const [query, setQuery] = useState("");
  const [picked, setView] = useState("best");
  const [order, setOrder] = useState("balance");
  const [types, setTypes] = useState<string[]>([]);
  const [sides, setSides] = useState<string[]>([]);
  const { data, error, loading, reload } = useApi<Report>(`/api/external-picks/lazyedge/board${day && `?day=${day}`}`);

  const view = picked === "best" && data && !data.best ? "top" : picked;
  const cards = (data?.cards ?? []).filter((p) =>
    inView(p, view, order) && (!types.length || types.includes(p.market)) &&
    (!sides.length || sides.includes(p.side)) && matchesName(p.selection, query));
  const closed = cards.filter((p) => p.status === "ganha" || p.status === "perdida");
  const profit = closed.reduce((sum, p) => sum + (p.profit ?? 0), 0);
  const isToday = data?.day === data?.today;
  const record = data?.indicated;
  const rule = data?.rule;
  const best = data?.best?.find((b) => b.key === order);
  if (view === "best") cards.sort((a, b) => (a.best?.[order] ?? 0) - (b.best?.[order] ?? 0));

  return (
    <>
      <PageHeader
        eyebrow="LazyEdge"
        title="Betting Intelligence do LazyEdge"
        description="Os palpites do LazyEdge no formato das nossas indicações. “Maior chance” são até 10 por dia, com a maior chance do LazyEdge, acima do acerto que empata, odd mínima de 1,30, no máximo 1 por jogador e 3 por jogo. As odds são dos mercados de previsão (Kalshi e Polymarket). Nada daqui muda os nossos palpites nem vai para o Bet Tracker."
        actions={<Link href="/lazyedge" className="text-sm text-primary underline-offset-4 hover:underline">Todos os palpites, um a um</Link>}
      />
      {error && <ErrorState error={error} onRetry={reload} />}
      {!data && !error && <LoadingGrid rows={6} />}
      {data?.error && (
        <p role="alert" className="rounded-xl border border-grade-moderate/40 bg-grade-moderate/10 px-4 py-3 text-sm">
          LazyEdge: {data.error}. Os números desta tela podem estar incompletos.
        </p>
      )}

      {data && record && (
        <>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-3 text-sm">
            <label className="flex items-center gap-2">
              <span className="text-muted-foreground">Dia</span>
              <input type="date" value={day || data.today} min={data.first ?? undefined} max={data.today} onChange={(e) => setDay(e.target.value)} className={dateInput} />
            </label>
            <PlayerSearch value={query} onChange={setQuery} />
            <Chips label="Tipo de aposta" options={MARKETS} value={types} onChange={setTypes} />
            <Chips label="Palpite" options={SIDES} value={sides} onChange={setSides} />
          </div>
          <div className="flex w-fit flex-wrap rounded-lg border border-border bg-card p-0.5 text-xs" role="radiogroup" aria-label="Grupo">
            {([...(best ? [["best", "50 melhores", "Até 50 por dia: chance de 60% ou mais e acima do acerto que empata"] as const] : []), ["top", "Maior chance"], ...(rule ? [["rule", "Regra", "Os que cumprem a regra de aposta"] as const] : []), ...GROUPS] as const).map(([key, label, title]) => (
              <button key={key} role="radio" aria-checked={view === key} title={title} onClick={() => setView(key)} className={cn("rounded-md px-3 py-1", view === key ? "bg-accent font-medium" : "text-muted-foreground")}>
                {label} <span className="tabular text-muted-foreground">{data.cards.filter((p) => inView(p, key, order)).length}</span>
              </button>
            ))}
          </div>

          <Section
            title={`${view === "best" ? "As 50 melhores" : view === "top" ? "Maior chance" : view === "rule" ? "Cumprem a regra" : view} · ${shortDate(data.day)}`}
            hint={loading ? "Atualizando…" : closed.length ? `${closed.filter((p) => p.status === "ganha").length} de ${closed.length} acertos, ${money(profit)} unidades` : `${cards.length} palpites`}
          >
            {isToday && data.cards.length > 0 && (
              <p className="text-xs text-muted-foreground">
                Hoje o LazyEdge abre de graça só {data.cards[0].matchup}. Os outros jogos aparecem amanhã, já com resultado, só para conferência: escolha o dia acima.
              </p>
            )}
            {view === "best" && data.best && (
              <>
                <div className="flex w-fit flex-wrap rounded-lg border border-border bg-card p-0.5 text-xs" role="radiogroup" aria-label="Ordem da lista">
                  {data.best.map((b) => (
                    <button key={b.key} role="radio" aria-checked={order === b.key} title={ORDER_HINTS[b.key]} onClick={() => setOrder(b.key)} className={cn("rounded-md px-3 py-1", order === b.key ? "bg-accent font-medium" : "text-muted-foreground")}>{b.label}</button>
                  ))}
                </div>
                <p className="text-xs text-muted-foreground">
                  {ORDER_HINTS[order]}. Só entra quem tem 60% ou mais de chance e passa do acerto que empata: a lista pode ter menos de 50, porque completar com o resto daria palpite ruim. “Chance corrigida” é a do LazyEdge descontado o que ele costuma exagerar; ela acompanha o preço do mercado e não prova vantagem.
                </p>
              </>
            )}
            {view === "best" && cards.length ? <BestTable picks={cards} order={order} fee={data.exchange_fee} /> : cards.length ? (
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {cards.map((p) => <PickCard key={`${data.day}|${p.selection}|${p.market}|${p.side}|${p.line}`} pick={p} fee={data.exchange_fee} minOdds={rule?.odds} />)}
              </div>
            ) : (
              <EmptyState title={data.cards.length ? "Nenhum palpite com esses filtros" : "Nenhum palpite do LazyEdge neste dia"}>
                {data.cards.length ? "Troque o grupo, o tipo ou o nome." : isToday ? "O jogo grátis do dia ainda não saiu ou não há jogo hoje." : "Escolha outro dia."}
              </EmptyState>
            )}
          </Section>

          {best && (
            <Section title={`Como foram as 50 melhores · ${best.label}`} hint="1 unidade por palpite, no preço do mercado de previsão">
              <Breakdown rows={best.rows} />
              <p className="text-xs text-muted-foreground">
                {best.rows.map((r) => r.ci95 && r.settled >= FEW ? `${r.label}: margem de erro do retorno de ${signedPct(r.ci95[0])} a ${signedPct(r.ci95[1])}. ` : r.settled ? `${r.label}: poucos palpites, ainda não prova nada. ` : "")}
                A lista foi montada olhando esses mesmos dias, então lucro futuro não está provado. A conta usa o preço médio do mercado de previsão e comprar custa mais: com isso e a taxa, o ganho pode ser zero ou negativo. Nas casas de aposta, nas 12 noites em que houve a mesma linha, não houve lucro.
              </p>
            </Section>
          )}

          {rule && (
            <Section title="Regra de aposta" hint={`palpites de ${shortDate(rule.first)} em diante`}>
              <p className="text-xs text-muted-foreground">
                Chance do LazyEdge de {pct(rule.chance, 0)} ou mais em pontos, rebotes ou assistências; a mesma linha numa casa com odd de {num(rule.odds, 2)} ou mais; projeção dele do lado do palpite; um por jogador. Só entra o jogo grátis, o único que dá para ver antes. O palpite fica guardado com a odd da primeira vez em que cumpriu tudo, e o resultado usa essa odd.
              </p>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <StatTile label="Palpites fechados" value={num(rule.settled, 0)} detail={`de ${num(rule.picks.length, 0)} guardados`} />
                <StatTile label="Acerto" value={pct(rule.win_rate)} detail={rule.settled ? `ele dizia ${pct(rule.said)}; empata com ${pct(rule.price)}` : undefined} />
                <StatTile label="Lucro (unidades)" value={money(rule.profit)} detail="1 unidade por palpite" tone={signTone(rule.profit)} />
                <StatTile label="Retorno" value={signedPct(rule.roi)} detail={rule.settled < FEW || !rule.ci95 ? "poucos palpites: ainda não prova nada" : `margem de erro: ${signedPct(rule.ci95[0])} a ${signedPct(rule.ci95[1])}`} tone={signTone(rule.roi)} />
              </div>
              <PickRows picks={rule.picks} chance />
            </Section>
          )}

          <Section title="Como foram as indicações “Maior chance”" hint={data.first ? `${record.days} dias, desde ${shortDate(data.first)}` : undefined}>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
              <StatTile label="Palpites fechados" value={num(record.settled, 0)} detail={`${num(record.wins, 0)} acertos`} />
              <StatTile label="Acerto" value={pct(record.win_rate)} detail={`ele dizia ${pct(record.said)}; empata com ${pct(record.price)}`} />
              <StatTile label="Lucro (unidades)" value={money(record.profit)} detail="1 unidade por palpite" tone={signTone(record.profit)} />
              <StatTile label="Retorno" value={signedPct(record.roi)} detail={record.ci95 ? `margem de erro: ${signedPct(record.ci95[0])} a ${signedPct(record.ci95[1])}` : undefined} tone={signTone(record.roi)} />
              <StatTile label="Retorno com a taxa" value={signedPct(record.roi_after_fee)} detail="estimativa" tone={signTone(record.roi_after_fee)} />
            </div>
            <p className="text-xs text-muted-foreground">
              O LazyEdge acerta menos do que diz nestas indicações, então o EV dos cards sai exagerado. E não é um lucro que daria para repetir daqui: conta todos os jogos (de graça, antes do jogo, só um por dia fica aberto), usa o preço médio entre compra e venda (comprar custa mais) e os dois mercados estão bloqueados no Brasil.
            </p>
          </Section>

          <Section title="Onde o LazyEdge acerta" hint="todos os palpites fechados até ontem">
            <div className="grid grid-cols-1 gap-6 2xl:grid-cols-2">
              {data.tables.map((t) => (
                <div key={t.title} className="min-w-0 space-y-2">
                  <h3 className="text-xs font-medium text-muted-foreground">{t.title}</h3>
                  <Breakdown rows={t.rows} />
                </div>
              ))}
            </div>
          </Section>
        </>
      )}
      <Disclaimer />
    </>
  );
}
