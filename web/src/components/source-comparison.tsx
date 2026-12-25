import { num, pct } from "@/lib/format";
import { cn } from "@/lib/utils";

type Side = "Over" | "Under";

/** Calculado na API (`compare_sources`): média, exclusões e lado são os mesmos do quadro do dia. */
export interface Comparison {
  sides: Partial<Record<Side, { market: number; two_sided: boolean; average: number; odds: number; bookmaker: string }>>;
  pick: { side: Side; probability: number } | null;
  note: string | null;
  risks: string[];
}

interface Props {
  data: Comparison;
  line: number;
  lineSource: string;
  model: { label: string; over: number; under: number; rawOver: number };
  history: { label: string; games: number; over: number; under: number } | null;
}

const SIDES: Side[] = ["Over", "Under"];

/** Modelo, mercado, média dos dois e histórico na mesma linha. */
export function SourceComparison({ data, line, lineSource, model, history }: Props) {
  const { Over: over, Under: under } = data.sides;
  const oneSided = [over, under].some((s) => s && !s.two_sided);
  const marketDetail =
    !over && !under
      ? "Sem cotação nesta linha"
      : oneSided
        ? "Odds de hoje sem a margem típica (a casa cota um lado só)"
        : over?.bookmaker !== under?.bookmaker
          ? "Odds de hoje sem a margem; cada lado na casa que paga mais, a soma pode não dar 100%"
          : "Odds de hoje sem a margem da casa";
  const share = (count: number) => (history?.games ? count / history.games : null);
  const rows: { label: string; detail: string; values: (number | null | undefined)[]; strong?: boolean }[] = [
    { label: "Modelo", detail: model.label + (pct(model.rawOver) !== pct(model.over) ? ` · sem calibração: ${pct(model.rawOver)} Over` : ""), values: [model.over, model.under] },
    {
      label: "Mercado",
      detail: marketDetail,
      values: [over?.market, under?.market],
    },
    { label: "Média", detail: "Modelo + mercado: a chance de acerto dos palpites", values: [over?.average, under?.average], strong: true },
    {
      label: "Histórico",
      detail: history?.games ? `${history.label}: ${history.games} jogos · não entra na média` : "Nenhum jogo no recorte",
      values: [share(history?.over ?? 0), share(history?.under ?? 0)],
    },
  ];

  return (
    <div className="rounded-xl border border-border px-4 py-3">
      <table className="tabular w-full text-sm">
        <caption className="pb-2 text-left text-xs text-muted-foreground">
          Linha {num(line)} · {lineSource}
        </caption>
        <thead>
          <tr className="border-b border-border text-xs text-muted-foreground">
            <th className="py-1.5 text-left font-medium">Fonte</th>
            {SIDES.map((side) => {
              const quote = data.sides[side];
              return (
                <th key={side} className="py-1.5 pl-3 text-right font-medium">
                  {side} {num(line)}
                  {quote && (
                    <span className="block font-normal">
                      {quote.bookmaker} {num(quote.odds, 2)}
                    </span>
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.label} className={cn("border-b border-border/60 last:border-0", row.strong && "bg-primary/10")}>
              <th scope="row" className="py-1.5 text-left font-medium">
                {row.label}
                <span className="block text-xs font-normal text-muted-foreground">{row.detail}</span>
              </th>
              {row.values.map((value, i) => (
                <td key={SIDES[i]} className={cn("py-1.5 pl-3 text-right", row.strong ? "text-base font-semibold" : "")}>
                  {pct(value)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="pt-2 text-sm">
        {data.pick ? (
          <>
            Lado mais provável:{" "}
            <strong>
              {data.pick.side} {num(line)} · {pct(data.pick.probability)}
            </strong>
          </>
        ) : (
          <>Sem lado indicado: {data.note}</>
        )}
      </p>
      {data.risks.length > 0 && (
        <ul className="list-disc pl-4 text-xs text-muted-foreground">
          {data.risks.map((risk) => (
            <li key={risk}>{risk}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
