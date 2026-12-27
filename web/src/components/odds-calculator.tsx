"use client";

import { useState } from "react";

import { DecimalField, StatTile } from "@/components/common";
import { money, num, parseDecimal, pct } from "@/lib/format";

/** Múltipla com as odds digitadas pela pessoa. A do Parlay Builder usa os cards do dia e a correlação. */
export function OddsCalculator() {
  const [odds, setOdds] = useState(["", ""]);
  const [stakeText, setStake] = useState("");
  const parsed = odds.map((o) => parseDecimal(o, 3) ?? 0);
  const stake = parseDecimal(stakeText, 2) ?? 0;
  const total = parsed.every((o) => o > 1) ? parsed.reduce((a, b) => a * b, 1) : null;

  return (
    <div className="grid gap-6 md:grid-cols-2">
      <div className="space-y-3 rounded-xl border border-border bg-card p-4">
        {odds.map((o, i) => (
          <div key={i} className="flex items-end gap-2">
            <DecimalField label={`Odd da seleção ${i + 1}`} value={o} onChange={(v) => setOdds(odds.with(i, v))}
              error={o && parsed[i] <= 1 ? "Digite uma odd maior que 1, como 1,87." : null} />
            {odds.length > 1 && (
              <button onClick={() => setOdds(odds.toSpliced(i, 1))} aria-label={`Remover seleção ${i + 1}`} className="px-2 py-1.5 text-sm text-muted-foreground hover:text-foreground">
                Remover
              </button>
            )}
          </div>
        ))}
        <button onClick={() => setOdds([...odds, ""])} className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-accent">
          Adicionar seleção
        </button>
        <DecimalField label="Valor da aposta" value={stakeText} onChange={setStake}
          error={stakeText && stake <= 0 ? "Digite um valor maior que 0, sem ponto de milhar, como 1000,00." : null} />
      </div>
      <div aria-live="polite" className="space-y-3">
        {total === null ? (
          <p className="text-sm text-muted-foreground">Preencha todas as odds para ver o resultado.</p>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3">
              <StatTile label="Odd total" value={num(total, 2)} />
              <StatTile label="Precisa acertar" value={pct(1 / total)} detail="para empatar no longo prazo" />
              <StatTile label="Retorno" value={stake > 0 ? money(stake * total) : "—"} detail={stake > 0 ? undefined : "digite o valor"} />
              <StatTile label="Lucro" value={stake > 0 ? money(stake * total - stake) : "—"} />
            </div>
            <p className="text-xs text-muted-foreground">
              Multiplica as odds, sem considerar a relação entre seleções do mesmo jogo. Para isso, use o Parlay Builder.
            </p>
          </>
        )}
      </div>
    </div>
  );
}
