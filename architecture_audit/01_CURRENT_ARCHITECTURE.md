# 01 — Arquitetura atual (Fase 1)

Data: 2026-12-12 · Commit auditado: `c625727` (main, sincronizada com origin) · Modo: somente leitura.
Toda afirmação abaixo vem do código ou de comando executado; números de linhas e contagens foram medidos.

## 0. Ambiente da auditoria

| Item | Situação verificada |
|---|---|
| Diretório citado na missão (`C:\Projetos\Projeto_NBA\nba-analytics-mvp`) | **não existe**. O repositório real é `C:\Projetos\NBA_MVP-main` (remote `Johnny117-maker/NBA_MVP`). |
| Agentes reais | software-architect, system-analyst, backend-engineer, frontend-engineer, data-engineer, database-architect, devops-engineer, security-engineer, qa-engineer, code-reviewer, general-purpose, Explore, web-fetch. **Não há** "ML Architect" nem "Open Source Researcher" dedicados: ML fica com o coordenador + data-engineer; pesquisa open source com general-purpose/web-fetch. |
| Skills | project-discovery, architecture-design, database-design, api-design, implementation-plan, testing, security-audit, release-management, ponytail(-audit/-review/-debt), superpowers. |
| Plugins | ponytail 5.3.3 (nível `full`, via hooks), superpowers, code-review, feature-dev, security-guidance, playwright, context7, pyright-lsp, typescript-lsp, github (conexão MCP falhou nesta sessão). |
| Ferramentas de análise | ruff, mypy, pytest-cov, tsc, eslint, `npm audit`. **Ausentes:** pydeps, import-linter, radon, bandit, pip-audit (não instaladas, sem autorização). O grafo de dependências foi extraído com um script AST próprio no scratchpad (não altera o projeto). |
| Paralelismo | agentes podem rodar em segundo plano; a máquina mostrou **pouca memória livre** nesta sessão (um processo em segundo plano foi encerrado pelo sistema), o que limita rodar suíte de testes e vários agentes pesados ao mesmo tempo. |

## 1. Inventário

| Camada | Pasta | Módulos .py / arquivos | Linhas |
|---|---|---|---|
| Núcleo "plano" | `src/*.py` | ~100 módulos num só pacote | 14 547 |
| Apostas / props | `src/betting/` | 10 | 1 870 |
| Motor de ML | `src/ml/` | 9 | 1 891 |
| Modelo de jogador (legado) | `src/player_model/` | 6 | 1 207 |
| Modelo de arremessos | `src/shot_model/` | 7 | 699 |
| Persistência principal | `src/store/` | 5 | 900 |
| UI Streamlit (componentes) | `src/ui/` | 23 (+ CSS) | 4 290 |
| UI Streamlit (páginas) | `pages/`, `app.py` | 17 + 1 | 4 017 |
| API | `api/` | 3 | 855 |
| Scripts / CLI | `scripts/` | 20 .py + 2 .ps1 | 1 931 |
| Frontend | `web/src` | 33 .ts/.tsx | 4 050 |
| Testes | `tests/` | 86 arquivos | — |
| Total Python analisado | | **177 módulos** | ~32 300 |

Dependências de execução (`requirements.txt`): streamlit, pandas, numpy, scikit-learn, xgboost, scipy, plotly, nba_api, requests, pyarrow. API: fastapi, uvicorn. Desktop: PyInstaller, PySide6. Web: next 16.5, react 19.3, recharts, tailwind 4, shadcn/base-ui. **Não há** Docker, ORM, ferramenta de migração, fila de tarefas nem cache externo.

## 2. C4 — Contexto

```mermaid
flowchart LR
    user([Usuário individual<br/>analista / apostador])
    subgraph sys[NBA Analytics Lab — máquina local]
        app[Sistema NBA_MVP]
    end
    espn[(ESPN site API<br/>placar, box score, lesões)]
    nbastats[(stats.nba.com / cdn.nba.com<br/>via nba_api)]
    sdv[(sportsdataverse<br/>parquet em GitHub Releases)]
    odds[(The Odds API<br/>PAGA, chave opcional)]
    opt[(balldontlie / api-sports / RapidAPI<br/>opcionais, por chave)]
    gh[(GitHub<br/>Actions + Releases + repo de arquivo)]
    stc[(Streamlit Community Cloud<br/>modo somente leitura)]

    user -->|navegador :3000 / :8501 / .exe| app
    app -->|HTTP polling| espn
    app -->|HTTP| nbastats
    app -->|download| sdv
    app -->|HTTP, consome créditos| odds
    app -.->|se houver chave| opt
    gh -->|cron 2 h / 3 h: coleta e publica| gh
    app <-->|lê pacote de dados / arquivo de palpites| gh
    stc -->|baixa Release data-latest| gh
```

## 3. C4 — Containers

```mermaid
flowchart TB
    subgraph local[Máquina do usuário]
        web[Next.js 16 :3000<br/>web/ — 100% client components]
        api[FastAPI :8000<br/>api/main.py + api/ml.py<br/>+ threads: SeasonSync, projeções ML]
        st[Streamlit :8501<br/>app.py + pages/ + src/ui/<br/>+ thread SeasonSync via sync_runtime]
        exe[Executável Windows<br/>PySide6 + Streamlit embutido]
        cli[Scripts CLI<br/>update_daily, ml_train, retrain_models…]
        core[[Núcleo Python src/<br/>biblioteca compartilhada, sem processo próprio]]
        subgraph dbs[7 arquivos SQLite em data/]
            nba[(nba.db<br/>jogos, box score, arremessos)]
            sync[(nba_sync.sqlite<br/>estado, odds_board, projeções ML, lease)]
            hist[(nba_history.sqlite<br/>acervo histórico)]
            ana[(nba_analysis.sqlite<br/>snapshots pré-jogo)]
            pred[(predictions.sqlite<br/>memória de previsões)]
            bt[(bet_tracker.sqlite<br/>apostas, odds_snapshots)]
            reg[(ml/registry.sqlite<br/>+ report.json + parquet)]
        end
        files[/models/props/*.joblib<br/>data/history/*.parquet/]
    end
    subgraph gha[GitHub Actions — gratuito]
        dp[daily-picks.yml<br/>cron 17 */2]
        dr[data-refresh.yml<br/>cron 47 */3]
        ci[tests.yml]
    end
    web -->|fetch JSON| api
    api --> core
    st --> core
    exe --> st
    cli --> core
    core --> dbs
    core --> files
    dp --> core
    dr --> core
```

Pontos verificados no código:
- `SeasonSync` (thread que consulta as fontes a cada ~30 s) é iniciado por **quatro** caminhos: `api/main.py:51` (lifespan), `src/sync_runtime.py:32` (Streamlit), `scripts/sync_current_season.py`, `src/daily_update.py:90` / `src/daily_automation.py:99`. A exclusão mútua entre processos é feita por uma tabela `sync_lease` (TTL 180 s) em `nba_sync.sqlite` (`src/live_store.py:59`).
- O cache do board é um dicionário em memória com TTL de 120 s (`api/main.py:80-85`), por processo.
- As projeções ML do dia rodam numa thread disparada pela primeira requisição do board (`src/ml/inference.py:277`), uma tentativa por dia e por processo (comentário `shortcut:` no próprio código).

## 4. Componentes do núcleo

```mermaid
flowchart TB
    subgraph ingest[Ingestão e sincronização]
        ss[season_sync.SeasonSync]
        lp[live_providers / live_store / live_types]
        du[daily_update / daily_automation]
        hs[history_sources / history_store / history_normalize]
        inj[injuries]
        of[betting/odds_feed — The Odds API]
    end
    subgraph persist[Persistência — 27 arquivos abrem sqlite3 diretamente]
        store[store/ — schema, games, predictions, pending]
        trk[betting/tracker]
        mlt[ml/tracking + ml/registry]
        arc[analysis_archive / result_archive / remote_archive]
    end
    subgraph models[Modelos — quatro pilhas de projeção de jogador]
        m1[betting/markets.player_market_prior<br/>+ prop_probability — usado pela API]
        m2[ml/ — walk-forward, registry, inference<br/>XGBoost / GB / linear — usado pela API]
        m3[prop_model + prop_training<br/>XGBoost de contagens, models/props — usado pelo Streamlit e arquivo diário]
        m4[player_model/ — Ridge/XGBoost<br/>usado pela página Jogadores e round_context]
        tm[model / team_strength — Elo + Ridge de times]
        sm[shot_model/ — zonas de arremesso]
    end
    subgraph decide[Decisão e apresentação]
        svc[betting/service.build_board]
        odds_[betting/odds — EV, edge, no-vig]
        grd[betting/grading]
        par[betting/parlay — cópula gaussiana]
        tp[today_picks / round_context — palpites do Streamlit]
    end
    ss --> lp --> store
    du --> ss
    hs --> store
    of --> lp
    svc --> m1 & m2 & tm & odds_ & grd & trk & mlt & tp
    m2 --> svc
    tp --> m3 & m4 & tm
```

## 5. Dependências entre camadas (arestas de import medidas)

Contagem de imports entre camadas (topo de arquivo + dentro de funções). Sem ciclos no nível de módulo com imports de topo (Tarjan); **95 imports são feitos dentro de funções**.

```mermaid
flowchart LR
    pages -->|96| core["src (núcleo plano)"]
    pages -->|81| ui[src.ui]
    ui -->|74| core
    app -->|5| core
    app -->|8| ui
    scripts -->|75| core
    scripts -->|7| ml[src.ml]
    scripts -->|2| betting[src.betting]
    api -->|13| core
    api -->|10| betting
    api -->|6| ml
    betting -->|16| core
    betting -->|2| ml
    ml -->|5| betting
    ml -->|12| core
    core -->|5| store[src.store]
    core -->|5| pm[src.player_model]
    core -->|6| shm[src.shot_model]
    core -->|1| ml
    shm -->|7| core
    store -->|3| core
```

Observações de dependência (fatos, a avaliar nas fases seguintes):
1. **Ciclo de camadas `src.betting` ↔ `src.ml`**, contornado com imports tardios: `ml/inference.py:23` importa `ML_STATE_PREFIX` de `betting/service.py`, e `betting/service.py:290,381,399` importa `ml.inference`/`ml.tracking` dentro de funções. `ml/tracking.py:23` depende de `betting/tracker`.
2. **Núcleo plano grande:** ~100 módulos e 14,5 mil linhas em `src/` sem subpacotes, misturando ingestão, persistência, modelos, desktop e nuvem.
3. **Maior fan-in:** `src.store` (40), `src.live_types` (37), `src.live_store` (22). **Maior fan-out:** `api.main` (26), `pages/7_Jogos` (20), `betting.service` (19).
4. **Lógica duplicada declarada no próprio código:** a docstring de `betting/markets.player_market_prior` diz "Mesma lógica de `prop_model.player_prior` (...), generalizada para qualquer coluna de mercado".
5. **Quatro pilhas de projeção de jogador** coexistem, e as duas interfaces usam pilhas diferentes (API: `betting/markets` + `ml/`; Streamlit: `prop_model`/`prop_training` + `player_model`). Para o mesmo jogador e a mesma linha, as interfaces podem mostrar probabilidades diferentes (a confirmar na Fase 2).
6. **Persistência dispersa:** 73 chamadas `sqlite3.connect(` em 27 arquivos; 36 `CREATE TABLE IF NOT EXISTS`; nenhuma ferramenta de migração (há `ALTER TABLE` pontuais em `src/store/schema.py:174,189`).

## 6. Frontend (fatos)

- 11 rotas no App Router (`/`, `analise`, `betting`, `erros`, `jogadores`, `jogos`, `modelos`, `multiplas`, `props`, `times`, `tracker`); **25 de 33 arquivos são `"use client"`**: os dados são buscados no navegador.
- Comunicação **centralizada** em `web/src/lib/api.ts` (`request`, `api.*`, hook `useApi` com `useState`/`useEffect`); nenhum `fetch` fora dele.
- Nenhum cálculo de EV/probabilidade encontrado no frontend (só formatação e larguras de barra).
- Tipos TypeScript (`Card`, `Board`, `GameRow`…) são **escritos à mão**; a API só declara `response_model` em 1 de 21 rotas (`/api/parlay`). Não há geração de tipos a partir do OpenAPI; o contrato entre back e front não é verificado automaticamente.

## 7. Fluxo de execução principal (requisição do quadro de oportunidades)

```mermaid
sequenceDiagram
    participant B as Navegador (Next.js)
    participant A as FastAPI /api/board
    participant I as ml.inference
    participant S as betting.service.build_board
    participant D as SQLite (nba.db, nba_sync, tracker, predictions)
    B->>A: GET /api/board
    A->>I: ensure_projections(dia) — 1ª vez no dia dispara thread
    I-->>D: (thread) baixa box score ESPN, projeta, grava ml_projections:<dia>
    A->>A: cache em memória (TTL 120 s)?
    A->>S: _settle_finished() + build_board()
    S->>D: load_context (histórico), live_games, lesões, odds_board, projeções ML
    S->>S: prior por jogador → binomial negativa → Platt 14 dias → (ML substitui se aprovado)
    S->>S: EV, edge, grading.assess
    S->>D: liquida apostas e previsões; grava previsões (predictions.sqlite)
    S-->>A: cards + readings + games
    A-->>B: JSON (sem response_model)
```

Efeito colateral notável: uma requisição GET de leitura (`/api/board`) **escreve** em `bet_tracker.sqlite` e `predictions.sqlite` (liquidação e registro), e pode disparar download de rede.

## 8. Fluxos agendados

```mermaid
flowchart LR
    c1[cron 17 */2 h<br/>daily-picks.yml] --> g1[generate_daily_archive.py] --> a1[(repositório de arquivo / artifact)]
    c2[cron 47 */3 h<br/>data-refresh.yml] --> r1[restaura nba-full do Release] --> u1[update_daily.py + update_injuries.py] --> b1[build_serving_bundle.py] --> rel[(Release data-latest)]
    rel --> cloud[Streamlit Cloud somente leitura]
    w[Windows Task Scheduler<br/>schedule_daily_update.ps1] --> u2[update_daily.py local]
    m[manual] --> t1[ml_train.py → data/ml/registry.sqlite]
    m --> t2[retrain_models.py → models/props]
```

## 9. Responsabilidades dos componentes principais

| Componente | Responsabilidade real | Consumidores |
|---|---|---|
| `api/main.py` | rotas HTTP, cache do board, CORS e bloqueio de escrita de outra origem, inicia SeasonSync | web |
| `src/betting/service.py` (630 l.) | monta o quadro: contexto, odds, prior, ML, EV, classificação, registro e liquidação | api |
| `src/betting/markets.py` | definição de 11 mercados, prior por jogador, P(over/under/push) | api, service, inference |
| `src/betting/odds.py` | implied, no-vig, margem, edge, EV com push | service, api |
| `src/betting/grading.py` | nota da oportunidade e riscos | service, api |
| `src/ml/*` | dataset ESPN, features, walk-forward, registry, inferência, memória de previsões | api, service, scripts |
| `src/prop_model.py` / `prop_training.py` | contagens XGBoost + referência Gamma-Poisson | Streamlit, arquivo diário |
| `src/player_model/` | projeção de minutos/PTS/REB/AST | Streamlit (Jogadores), round_context |
| `src/model.py`, `team_strength.py` | Elo + Ridge de times | service, Streamlit |
| `src/season_sync.py` | monitor de jogos, resultados e lesões | api, Streamlit, scripts |
| `src/store/` | schema e acesso a `nba.db` | 40 módulos |
| `src/ui/` + `pages/` | interface Streamlit | usuário |
| `web/` | interface Next.js | usuário |

## 10. Pendências para as próximas fases

- Confirmar se as pilhas de modelo produzem números divergentes para o mesmo jogador/linha (Fase 2/6).
- Medir concorrência real de escrita no SQLite entre API, Streamlit e scripts (Fase 7).
- Avaliar se o Streamlit ainda é necessário ou se é duplicação de interface (Fase 10).
- Tabelas vazias em `nba.db` (`player_predictions`, `team_predictions`, `team_advanced_stats`, `model_training_log`): código morto ou fluxo quebrado (Fase 5/7).
