# 04 — Arquitetura do frontend (Fase 4)

Fontes: agente `frontend-engineer` (somente leitura; executou `npx tsc --noEmit` e `npx eslint src`) + verificação do coordenador ([verificado]).

## 1. Resumo

`web/` é um Next.js 16 (App Router) usado como **SPA**: 25 de 33 arquivos são client components, todo acesso à API passa por `web/src/lib/api.ts` (`request`, `api.*`, `useApi`). **Não há cálculo de EV, probabilidade ou escolha de lado no cliente.** `tsc` e `eslint` passam sem erros nem avisos (saída 0 nos dois). Os problemas são de contrato (tipos sem vínculo com a API), apresentação (cor "favorável" que pode contradizer o lado) e código morto (pasta `components/ui`).

## 2. Achados

| ID | Prior. | Estado | Achado | Evidência |
|---|---|---|---|---|
| FE-01 | P2 | CONFIRMED | Tipos TS escritos à mão sem contrato: `/api/board`, `/api/games`, `/api/overview` não têm `response_model`; renomear campo no backend não quebra o `tsc`. | `web/src/lib/api.ts:37-154`; `api/main.py:141-176` |
| FE-02 | P3 | CONFIRMED | Divergências campo a campo: `raw_probability` pode ser `null` (ML); `line_movement` sem `first_at/last_at`; `GameProjection` sem `home_sigma/away_sigma/brier_score`; `side` como `string` livre. Cinco campos tipados nunca lidos. | `service.py:255,127-132`; `tracker.py:303-305` |
| FE-03 | P2 | CONFIRMED [verificado] | Cor "favorável" recalculada como `projection − line`, enquanto o backend escolhe o lado pela **probabilidade calibrada**. Um card Under com P=60% pode aparecer vermelho com "+0,4 vs linha". Relevante para a queixa de "recomendação contraditória". | `web/src/components/charts.tsx:28-29`; `service.py:524-525` |
| FE-04 | P3 | CONFIRMED | Rótulo do lado traduzido de 3 formas diferentes (`cover` aparece cru em múltiplas e betting). | `opportunity-card.tsx:108`, `multiplas/page.tsx:100`, `betting/page.tsx:236` |
| FE-05 | P3 | CONFIRMED | A dica diz "EV = p × odd − 1", o backend calcula `p×(odd−1) − (1−p−push)`; `push_probability` nunca é exibido. Os valores de EV/edge exibidos estão certos (frações, formatadas corretamente). | `opportunity-card.tsx:137`; `odds.py:43-47` |
| FE-06 | P2 | CONFIRMED [verificado], corrigido na revisão | `components/ui/` (10 arquivos, 796 linhas shadcn/base-ui) não é importado por nenhum arquivo; as páginas usam 29 controles nativos estilizados à mão. Dependências possivelmente órfãs: `@base-ui/react`, `class-variance-authority`, `clsx`, `tailwind-merge`. **`shadcn` NÃO é órfão:** `globals.css:3` faz `@import "shadcn/tailwind.css"`; removê-lo quebra o CSS. | grep sem importadores; `web/src/app/globals.css:3` |
| FE-07 | P2 | CONFIRMED | Rótulos de mercado em 4 fontes (`lib/ml.ts` 8 mercados, `modelos/page.tsx` 4, `props/page.tsx` 11, backend 11) com nomes diferentes; o backend já envia `market_label`. | `lib/ml.ts:1-10`, `modelos/page.tsx:22`, `props/page.tsx:13-16` |
| FE-08 | P3 | LIKELY | MAE ponderada recalculada no cliente; `f.test[f.selected]` pode lançar TypeError; o backend já tem `gates.mae_candidate`. | `ml-center.tsx:242` |
| FE-09 | P3 | CONFIRMED | Estado: retry errado em `analise`; erro de board ignorado em `props`; `useApi` mantém dado do path anterior sem indicar recarga; sem revalidação (página fica parada); `parlay-store` descarta a 13ª seleção em silêncio; `eslint-disable exhaustive-deps` esconde resultado desatualizado em `multiplas`. | `analise/page.tsx:100`, `props/page.tsx:37`, `api.ts:192-215`, `multiplas/page.tsx:43,58` |
| FE-10 | P2 | CONFIRMED | Acessibilidade: `<tr onClick>` sem teclado; radiogroups sem navegação por setas. Pontos bons: `role="alert"`, `aria-current`, `sr-only`, `aria-hidden`. | `props/page.tsx:342`; `betting:114` etc. |
| FE-11 | — | ACCEPTED | Filtros e ordenações no cliente não mudam a semântica; `parlay-store` guarda só ids; múltipla calculada no backend. | |

Descartado na verificação: a suspeita de que `_find_card` (`api/main.py:119`) extrairia o dia errado do id do card. A chave do jogo é `"{day}:{home}:{away}"` (`src/live_types.py:95`), então `split(":",1)[0]` devolve o dia corretamente. **NOT_REPRODUCED.**

## 3. Respostas da missão

1. **Estrutura sustentável?** Sim no tamanho atual; `OpportunityCard`, `common.tsx` e `useApi` são bem reutilizados.
2. **Duplicação de componentes?** Sim em 4 pontos: rótulo de lado, rótulos de mercado, radiogroup segmentado (4 cópias), grade de cards; e a pasta `ui/` morta.
3. **Lógica estatística no front?** Não há recálculo de probabilidade/EV. Exceções de apresentação: FE-03, FE-05, FE-08.
4. **API centralizada?** Sim, 100% via `lib/api.ts`.
5. **Tipos refletem contratos?** Quase; divergências pequenas (FE-02) e nenhum mecanismo que impeça a deriva (FE-01).
6. **Problemas de estado?** Sim, pontuais (FE-09).
7. **Cresce sem grande refatoração?** Sim, após FE-01/06/07.

**Server Components / trocar Next.js:** não justificados. Ferramenta local, dados voláteis, interação intensa e backend com cache; Server Components só ganhariam o primeiro paint. Uma SPA em Vite seria mais leve, mas sem ganho funcional que pague a migração. **Manter Next.js.**
