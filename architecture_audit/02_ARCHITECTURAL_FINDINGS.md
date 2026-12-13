# 02 — Achados arquiteturais consolidados (Fase 2)

Fontes: agentes `software-architect` (ARCH), `system-analyst` (FLOW), `backend-engineer` (BE, detalhado em 03), `frontend-engineer` (FE, detalhado em 04). Todos em modo somente leitura.
O coordenador verificou no código ou nos dados os itens marcados **[verificado]** e ajustou o estado quando a evidência não sustentava a conclusão do agente.

## 1. Os cinco problemas estruturais (síntese)

1. **Não existe uma fonte única de "previsão oficial".** Quatro pilhas de projeção (ARCH-01/11), cinco mecanismos de captura pré-jogo (FLOW-01) e quatro rotinas de liquidação com critérios diferentes (FLOW-02). As duas interfaces (Streamlit e web) exibem números de modelos diferentes para o mesmo jogador, e até dentro da API a página do jogador diverge do board (ARCH-02).
2. **Leitura com efeito colateral.** GETs liquidam, gravam previsões, treinam o modelo de times e fazem backtest, sob um lock global (BE-01/02/03, ARCH-03).
3. **Concorrência SQLite sem disciplina.** 73 conexões ad hoc, sem WAL (exceto um banco), timeouts diferentes, threads de 2 processos escrevendo nos mesmos arquivos, trava entre processos com TTL sem renovação (BE-04/05, FLOW-05/06).
4. **Regras de negócio repetidas com valores diferentes** entre Streamlit e API (FLOW-10), fórmulas repetidas (ARCH-08), resolução de times em 5 lugares (ARCH-07).
5. **Contrato API ↔ frontend não verificado** (FE-01, BE-10).

O que **não** é problema: não há abstração prematura (sem `ABC`/`Protocol`/`Repository`/`Factory`), a matemática de odds está centralizada em `src/betting/odds.py`, `grading.py` é puro e testável, o frontend não recalcula probabilidades, `tsc`/`eslint` passam, e não há ciclos de import de topo.

## 2. Tabela de achados

| ID | P | Estado | Achado | Evidência principal |
|---|---|---|---|---|
| ARCH-01 | P1 | CONFIRMED [verificado] | `prop_model.player_prior` e `betting/markets.player_market_prior` com o mesmo algoritmo e pesos (0,6/0,4; 0,7/0,3; `tail(40/20/10)`; variância `max(var, 1,3·mean, mean+0,1)`; shape em [1,60]); a docstring admite a cópia. | `src/prop_model.py:35-74`; `src/betting/markets.py:81-122` |
| ARCH-02 | P1 | CONFIRMED [verificado] | `/api/players/{id}` calcula a probabilidade **sem** a projeção ML que o board usa; o mesmo jogador/linha pode ter probabilidades diferentes entre telas da web. Ainda chama `get_board()` só para obter a calibração. | `api/main.py:262-296`; `service.py:523-527` |
| ARCH-03 | P1 | CONFIRMED [verificado] | GET escreve e liquida duas vezes por rebuild (`_settle_finished` + `build_board._settle`). | `api/main.py:111-112`; `service.py:422,583` |
| ARCH-04 | P1→P2 | CONFIRMED [verificado] | Ciclo `betting` ↔ `ml`: `ml/inference.py:23` importa `betting.service` só para uma constante; `ml/tracking` (que na prática é a memória de cards do board) depende de `betting/tracker`. Rebaixado para P2: funciona, o risco é de manutenção. | |
| ARCH-05 | P2 | CONFIRMED [verificado] | Domínio dependente do Streamlit: `src/round_context.py:9` (`import streamlit`, `@st.cache_data` misturado com treino); `sync_runtime.py` usa `st.session_state`. | |
| ARCH-06 | P2 | ACCEPTED | `deploy_mode` troca `sqlite3.connect` no processo para garantir somente leitura na nuvem. Funciona; documentar. | `src/deploy_mode.py:68-76` |
| ARCH-07 | P2 | CONFIRMED | Resolução de time em 5 lugares com regras diferentes; dois parsers do placar ESPN; `store/predictions.py:209` normaliza nome sem remover acentos. | `live_providers.py:141`, `nba_schedule.py:70,215`, `daily_games.py:50`, `store/predictions.py:195-209` |
| ARCH-08 | P2 | CONFIRMED | `_logit` duplicado; duas calibrações Platt; binomial negativa com tratamento de borda diferente em 2 lugares; combinação de dispersão em 3 lugares. | `backtest.py:101,123`; `ml/calibration.py:16,65,79`; `prop_probability.py:13,22` |
| ARCH-09 | P2 | CONFIRMED | Persistência espalhada: `CREATE TABLE` em 9 módulos; SQL direto em páginas Streamlit e na API. | `pages/13_Marcacoes.py:210-222`; `api/main.py:491-509` |
| ARCH-10 | P2 | CONFIRMED | 20 funções ≥ 80 linhas (AST). Maiores: `ui/players_projection.projection_tab` 417, `ui/players_tabs.profile_tab` 226, `betting/service.build_board` 202, `season_sync._run_locked` 134. | |
| ARCH-11 | P2 | LIKELY | Quatro pilhas sem dono declarado: API → `markets`+`ml`; ao vivo Streamlit → `prop_model`; arquivo diário → `prop_training`; página Jogadores → `player_model`. Divergência numérica não medida. | `ui/live.py:17`, `analysis_archive.py:21`, `pages/1_Jogadores.py:16` |
| ARCH-12 | P3 | CONFIRMED | Dois `today_et`, dois `EASTERN`, `ZoneInfo("America/New_York")` literal 3×. | `daily_games.py:43`, `service.py:49` |
| FLOW-01 | P1 | CONFIRMED | Cinco mecanismos gravam "palpite pré-jogo", com modelos diferentes, em 4 lugares (`predictions.sqlite`, `daily_snapshots` local, `daily_snapshots` GitHub, `nba.db.player/team_predictions`). Sem fonte de verdade declarada. | `service._record`; `analysis_archive.run_daily_analysis`; `daily_automation`; `ui/teams_sections.py:176`; `ui/players_projection.py:330` |
| FLOW-02 | P1 | CONFIRMED (código) [verificado] | Quatro liquidações com critérios diferentes. `tracker.resolve` marca **"anulada"** quando o time tem box score e o jogador não; `prediction_results` é imutável (gatilhos), então um VOID errado é permanente. `resolve_snapshots` exige box completo e consulta aliases. | `tracker.py:138-150`; `ml/tracking.py:71-74`; `analysis_archive.py:387-409` |
| FLOW-03 | P1→P2 | LIKELY, **não observado nos dados** [verificado] | A reconciliação de IDs (`entity_ids.py:26-36`) atualiza `player_game_stats` e `player_predictions`, mas não `bets` nem `predictions.sqlite`. Nos dados reais: 167 VOIDs (56 jogo/jogador/mercado), **nenhum** com `player_id` provisório negativo. Risco real no código, sem caso observado. | consulta somente leitura em `data/predictions.sqlite` |
| FLOW-04 | P2 | CONFIRMED | Correções de box score não propagam para `prediction_results`/`bets` já liquidados (imutáveis); só os snapshots são recalculados. | `live_store.py:305-312`; `analysis_archive.py:433-439` |
| FLOW-05 | P1 | LIKELY | `sync_lease` com TTL de 180 s sem renovação durante `_run_locked`, que pode baixar arquivos e treinar; outro processo pode assumir no meio. | `live_store.py:59-66` |
| FLOW-06 | P2 | CONFIRMED | Threads auxiliares do `SeasonSync` (histórico, lesões, arquivo remoto) protegidas só por processo; API + Streamlit abertos = coletas paralelas no mesmo SQLite. | `season_sync.py:170-178` |
| FLOW-07 | P2 | CONFIRMED | Projeções ML podem ficar vazias o dia inteiro: o estado é gravado mesmo sem jogos/modelo e não é recalculado; falha de rede só tenta de novo ao reiniciar. | `inference.py:255,268,280,289` |
| FLOW-08 | P2 | CONFIRMED | Captura local sem a janela de 6 h que o GitHub usa; a primeira captura congela e a do GitHub tem prioridade na leitura: local e remoto divergem. | `daily_automation.py:31,115`; `analysis_archive.py:170-176,546` |
| FLOW-09 | P2 | CONFIRMED | `resolve_team_predictions` casa pelo primeiro jogo com `game_date > created_at`: previsão registrada no dia do jogo é liquidada no confronto seguinte. Tabelas locais vazias, impacto atual baixo. | `store/predictions.py:15-44,94` |
| FLOW-10 | P2 | CONFIRMED | Regras repetidas com valores diferentes Streamlit × API: probabilidade mínima 0,55 calibrada × 0,60 sem calibração; mercados 5 × 3; médias mínimas diferentes; lesão "Provável" excluída no Streamlit e só rebaixada na API. | `service.py:43-45`; `ui/live.py:385,403`; `prop_model.py:16,224`; `injuries.py:161-165` |
| FLOW-11 | P2 | LIKELY | Cache do modelo de times indexado pelo mtime de `nba.db`, que o sync altera a cada `persist_final`: retreino frequente em GET. Não medido. | `service.py:64,90-98` |
| FLOW-12 | — | **REFUTADO** (2026-12-13, medido) | Hipótese original: uma linha nova a cada variação mínima de probabilidade. Medição por (jogo, jogador, mercado, lado, linha, casa): **nenhum** grupo repete só por probabilidade; os 7 430 grupos repetidos mudam de versão, e 7 334 trocam **uma única vez** do método estatístico para o ML quando as projeções do dia ficam prontas. A média de 5,7 linhas agrupava linhas e casas diferentes do mesmo jogador. Gravar uma linha por versão é o desenho certo. | `tracking.prediction_id`; consulta em `predictions.sqlite` |
| FLOW-13 | — | ACCEPTED | Falhas de fonte têm cooldown e fallback (ESPN 300 s, stats.nba.com 600 s); odds com falha parcial preservam as antigas. Exceção: `_settle_finished` na API não captura `sqlite3.Error` (vira HTTP 500). | `season_sync.py:231-241,291-293,347-349` |
| BE-01…14 | P1–P3 | ver 03 | Lock global, GET com escrita, health caro, SQLite sem WAL, conexões não fechadas, corrida nas odds pagas, treino duplicado, regras em rotas, SQL na API, contratos ausentes. | `03_BACKEND_ARCHITECTURE.md` |
| FE-01…11 | P2–P3 | ver 04 | Contrato não verificado, cor "favorável" contraditória, `components/ui` morto, rótulos de mercado em 4 fontes, estado e acessibilidade. | `04_FRONTEND_ARCHITECTURE.md` |

## 3. Diagramas (system-analyst)

### 3.1 Ponta a ponta

```mermaid
flowchart LR
  subgraph Fontes
    ESPN[ESPN / sportsdataverse]; NBA[stats.nba.com / NBA live]; ODDS[The Odds API]; INJ[Boletim de lesões]; GH[GitHub Release / arquivo]
  end
  ESPN & NBA --> SS[SeasonSync._run_locked<br/>lease 180 s]
  SS -->|persist_final| DB[(nba.db)]
  SS -->|save_live_games| ST[(nba_sync.sqlite)]
  INJ --> ST
  GH --> AR[(nba_analysis.sqlite)]
  ODDS -->|POST /api/odds/refresh| ST
  ODDS --> TR[(bet_tracker.sqlite odds_snapshots)]
  DB --> CTX[service.load_context]
  ESPN -->|download_player_boxes| MLI[ml.inference.run_projections thread]
  MLI --> ST
  CTX --> BB[service.build_board<br/>calibração + grading]
  ST --> BB
  BB --> API[FastAPI] --> WEB[Next.js]
  DB --> PM[prop_model / prop_training / player_model] --> SL[Streamlit]
  AR --> SL
  BB -->|_record| PRED[(predictions.sqlite)]
  WEB -->|POST /api/bets| TR
  DB -->|resolve| SET[_settle_finished]
  SET --> PRED & TR
  DB -->|resolve_snapshots| AR
```

### 3.2 Captura e liquidação de previsões (duplicações em vermelho)

```mermaid
flowchart TB
  subgraph Captura
    C1[API build_board._record<br/>a cada rebuild]:::dup
    C2[run_daily_analysis<br/>monitor local, sem janela]:::dup
    C3[generate_daily_archive<br/>GitHub, janela 6 h]:::dup
    C4[log_team_prediction<br/>botão Streamlit]:::dup
    C5[log_player_prediction<br/>botão Streamlit]:::dup
  end
  C1 --> P1[(predictions.sqlite<br/>imutável)]
  C2 --> S1[(daily_snapshots local)]
  C3 --> S2[(daily_snapshots github)]
  C4 --> T1[(nba.db team_predictions)]
  C5 --> T2[(nba.db player_predictions)]
  subgraph Liquidação
    L1[tracking.settle_predictions<br/>tracker.resolve, sem alias]:::dup
    L2[tracker.settle_bets<br/>tracker.resolve, sem alias]:::dup
    L3[resolve_snapshots<br/>box completo + alias, reavalia 14 d]:::dup
    L4[resolve_team/player_predictions<br/>casa por data > created_at]:::dup
  end
  P1 --> L1
  B[(bets)] --> L2
  S1 & S2 --> L3
  T1 & T2 --> L4
  L1 -. pode divergir .- L3
  classDef dup fill:#fde2e2,stroke:#b60205
```

## 4. Princípios (somente onde há evidência)

| Princípio | Situação | Onde |
|---|---|---|
| SRP / SoC | Violado | `build_board` (202 linhas: contexto, liquidação, cards, leituras, gravação); `round_context` (cache de UI + treino); SQL na UI/API |
| DRY | Violado | ARCH-01, 02, 07, 08, 12; FLOW-01, 02, 10; FE-04, 07 |
| Dependency Inversion | Violado pontualmente | domínio → Streamlit (ARCH-05); `ml` → `betting.service` (ARCH-04); caminhos globais que obrigam monkeypatch nos testes |
| KISS | **Respeitado** | sem camadas ou interfaces desnecessárias |
| Clean Architecture | **Não recomendada** | custo maior que o benefício para 1 desenvolvedor e 1 usuário |

## 5. Decisão de negócio em aberto

Qual é a **previsão oficial** de cada superfície e qual liquidação vale? Hoje: o Bet Tracker é a verdade das apostas, `predictions.sqlite` registra o que a web mostrou, `daily_snapshots` (com prioridade GitHub) registra o que o Streamlit mostrou, e nada reconcilia os três. Isso precisa de uma decisão do dono do projeto antes de qualquer unificação.

## 6. Pendências

- Medir divergência numérica entre as quatro pilhas para o mesmo jogador e dia (exige executar o código sobre uma **cópia** de `data/`).
- Medir tempos de `build_board`, `train_models`, `probability_backtest` e a duração de `_run_locked` (confirma FLOW-05 e FLOW-11).
- Revisão independente (`code-reviewer`) de todos os achados, prevista para o fim da auditoria.
