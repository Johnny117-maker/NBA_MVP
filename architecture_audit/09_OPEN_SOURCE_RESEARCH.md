# 09 — Pesquisa open source (Fase 9)

Fontes: agente `general-purpose` (consultas em 2026-12-12 à API pública do GitHub, PyPI, npm e páginas oficiais; nada instalado) + verificação do coordenador no código do projeto.
"verificado (GH)" = licença SPDX / datas lidas em api.github.com. Licença e atividade **não** foram tiradas de memória.

## 1. Dados NBA

| Projeto | Linguagem | Licença | Atividade | O que resolve / integração | Custo | Decisão |
|---|---|---|---|---|---|---|
| [nba_api](https://github.com/swar/nba_api) | Python | MIT, verificado (GH) | v1.12.0 em 2026-10-24 | já usado; cliente de stats.nba.com | grátis (termos da NBA à parte) | **Manter** |
| [sportsdataverse-data releases](https://github.com/sportsdataverse/sportsdataverse-data) | dados parquet/csv | CC-BY-4.0, verificado (GH) | assets de 2026-12-11 | já usado (box score, pbp, arremessos, crosswalk) | grátis com atribuição | **Manter** |
| [sportsdataverse-py](https://github.com/sportsdataverse/sportsdataverse-py) | Python | MIT, verificado | v0.2.0 em 2026-12-11 | funções `load_nba_*` sobre os mesmos parquets | grátis | **Avaliar** só se substituir código de download próprio |
| hoopR | R | MIT, verificado | push 2026-12-12 | gera os dados acima; outro ecossistema | grátis | **Rejeitar** como dependência |
| balldontlie | API REST | cliente Python sem licença (GH) | push 2025-09-17 | box score básico | grátis a 5 req/min; página oficial de preços deu 404 → **não verificado** | **Rejeitar** (redundante) |
| papagorgio23/vegaslines | dados | MIT, verificado | push 2024-05-10 | só linhas de jogo, sem props | grátis | **Rejeitar** |
| The Odds API (histórico) | API | proprietária | — | props históricas desde 2023-05-03; não incluídas no plano grátis (verificado em the-odds-api.com) | **pago** | **Rejeitar** (custo) |

**Linhas históricas de props gratuitas e legais: nenhuma fonte encontrada.** A alternativa legal e grátis é o próprio projeto acumular as linhas que já consulta (`odds_snapshots`, 12 083 linhas até agora) — o que é exatamente o insumo para medir a calibração nas linhas reais (ML-03).

**Termos de uso da NBA (risco a conhecer):** nba.com/termsofuse, Seção 9: as estatísticas "may not be used in connection with any gambling activity"; Seção 1: download apenas para "personal, noncommercial use" (verificado por resumo da página; citações truncadas). Para uso pessoal é zona cinzenta; o projeto **não deve ser distribuído nem comercializado** nessa forma. Termos da ESPN (API não oficial): não verificados.

## 2. Identidade de jogador e jogo (crosswalk ESPN ↔ NBA)

| Recurso | Licença | Situação no projeto (verificado no código) | Decisão |
|---|---|---|---|
| `nba_player_crosswalk_{season}` (sportsdataverse) | CC-BY-4.0 | **Já usado** na ingestão (`live_providers.py:135` → `season_sync.py:273` → `live_store.resolve_player`), mas `parse_crosswalk` só aceita o par quando os nomes ESPN e NBA batem exatamente (`season_sync.py:133-146`), descartando o `match_confidence` do próprio arquivo. **Não usado** por `ml/inference.link_players`, que casa por nome em memória. | **Estender** o uso existente: um crosswalk persistido usado também pelo ML e pela reconciliação (DATA-02). |
| `nba_schedule_crosswalk` (`espn_game_id` ↔ `nba_game_id`) | CC-BY-4.0 | **Não usado.** | **Adotar**: resolve a causa de DATA-01 (arremessos com id NBA duplicando os com id ESPN). |
| `nba_team_crosswalk` | CC-BY-4.0 | não usado | Avaliar para as 5 resoluções de time (ARCH-07). |

Correção do coordenador: o agente recomendou "adotar o crosswalk de jogadores" sem saber que ele já existe no código. A recomendação válida é **estender** o de jogadores e **adotar** o de jogos. Antes de qualquer uso, medir nos dados reais a proporção de pares com `match_confidence < 1`.

## 3. Armazenamento, consulta e backup

| Projeto | Licença | Atividade | Integração / custo | Decisão |
|---|---|---|---|---|
| `sqlite3.Connection.backup` / `VACUUM INTO` (stdlib) | domínio público | — | backup online consistente mesmo com o banco em uso (sqlite.org/backup.html); não copiar só o `.db` em WAL (sqlite.org/wal.html) | **Adotar** (DB-01/OPS-10) |
| SQLite WAL | — | — | leitores não bloqueiam o escritor; **um escritor por vez**; não usar em disco de rede (verificado) | **Aplicar** em `nba.db` e `nba_sync` (DB-04) |
| [Litestream](https://github.com/benbjohnson/litestream) | Apache-2.0, verificado | v0.5.20 em 2026-12-08; binário Windows; serviço via `sc.exe` como admin | backup contínuo | **Avaliar depois** (excesso para 1 usuário) |
| [DuckDB](https://github.com/duckdb/duckdb) | MIT, verificado | 2.0.1 em 2026-11-20 | lê parquet e SQLite direto | **Avaliar** só com lentidão medida |
| [Polars](https://github.com/pola-rs/polars) | MIT, verificado | 2.2.0 em 2026-11-24 | substituiria pandas | **Rejeitar** (reescrita sem ganho demonstrado) |

## 4. ML ops leve

| Projeto | Licença | Atividade | Decisão |
|---|---|---|---|
| joblib (já instalado) | BSD | — | **Adotar** para persistir o modelo vencedor + SHA-256 no registry (ML-01). A documentação do scikit-learn restringe pickle/joblib a artefatos "from a trusted and verified source" — aqui os artefatos são gerados localmente, risco aceitável. |
| [skops](https://github.com/skops-dev/skops) | MIT, verificado | v0.16.0 em 2026-09-24 | **Avaliar** só se modelos vierem de fora; suporte a XGBoost não verificado |
| [MLflow](https://github.com/mlflow/mlflow) | Apache-2.0, verificado | 3.18.1 em 2026-12-09 | **Rejeitar**: o registry próprio já cobre |
| [DVC](https://github.com/treeverse/dvc) | Apache-2.0, verificado | push 2026-12-01 | **Rejeitar**: um hash do dataset basta |
| [Optuna](https://github.com/optuna/optuna) | MIT, verificado | push 2026-12-11 | **Avaliar depois** |
| [Evidently](https://github.com/evidentlyai/evidently) | Apache-2.0, verificado | push 2026-09-29 | **Rejeitar** por ora |
| scikit-learn `IsotonicRegression` / `CalibratedClassifierCV` | BSD-3 | ativo | **Avaliar** como comparação dentro do walk-forward |
| statsmodels (NB) | BSD-3, verificado | ativo | **Avaliar** só como checagem offline da dispersão |

## 5. Contrato API ↔ frontend

| Projeto | Licença | Versão | Decisão |
|---|---|---|---|
| [openapi-typescript](https://github.com/openapi-ts/openapi-typescript) | MIT, verificado | 7.13.0 | **Adotar** como devDependency: gera um `.d.ts` do `/openapi.json`; CI falha com `git diff --exit-code`. Depende de as rotas terem `response_model` (BE-10). |
| [@hey-api/openapi-ts](https://github.com/hey-api/hey-api) | MIT, verificado | 0.99.0 (pré-1.0) | Avaliar só se quiser cliente gerado |
| [orval](https://github.com/orval-labs/orval) | MIT, verificado | 8.53.0 | Rejeitar (gera hooks React Query/SWR que o projeto não usa) |

## 6. Agendamento

Windows Task Scheduler (**manter**; serve também ao backup); APScheduler (MIT, 3.11.3; **avaliar** só se as threads falharem); Prefect e Dagster (Apache-2.0; **rejeitar**: exigem servidor e UI).

## 7. Observabilidade

| Item | Licença | Decisão |
|---|---|---|
| `logging.handlers.RotatingFileHandler` (stdlib) | — | **Adotar** (OPS-09; confirmado que não existe no código) |
| structlog | MIT OR Apache-2.0 | Rejeitar (a stdlib basta) |
| Sentry self-hosted | **FSL-1.1-Apache-2.0**, verificado — *source-available*, **não é open source OSI** | Rejeitar |
| Sentry SaaS (plano Developer) | proprietária; grátis 5 000 erros/mês (verificado) | Rejeitar (dados a terceiros sem necessidade) |
| Uptime Kuma | MIT | Rejeitar (app local) |
| Prometheus + Grafana | Apache-2.0 + **AGPL-3.0** (Grafana, verificado) | Rejeitar (desproporcional) |

## 8. Projetos similares

| Repositório | Licença | Último push | Avaliação |
|---|---|---|---|
| kyleskom/NBA-Machine-Learning-Sports-Betting | **sem licença** (reuso não permitido) | 2026-11-11 | resultados de jogo, não props; só leitura |
| georgedouzas/sports-betting | MIT | 2026-11-15 | toolkit genérico de backtest; referência apenas |
| parlayparlor/nba-prop-prediction-model | MIT | 2024-12-20 | mais simples que o atual; rejeitar |
| outros pequenos | mistas | 2024–2025 | parados; rejeitar |

Nenhum é mais completo que o NBA_MVP (cópula, walk-forward com gates, bet tracker). Não há substituição com ganho.

## 9. Síntese

**Adotar agora** (cada item ligado a um achado):
1. `sqlite3.backup` + Task Scheduler → DB-01 / OPS-10.
2. Crosswalk de **jogos** do sportsdataverse + extensão do crosswalk de **jogadores** já existente → DATA-01 / DATA-02.
3. joblib + SHA-256 no registry → ML-01 / ML-04.
4. openapi-typescript (depois de `response_model` nas rotas) → FE-01 / BE-10.
5. `RotatingFileHandler` → OPS-09.

**Avaliar depois:** Litestream, DuckDB, skops, Optuna, isotônica × Platt no walk-forward, statsmodels, APScheduler, @hey-api/openapi-ts.

**Rejeitar:** balldontlie, histórico pago de props, Polars, MLflow, DVC, Evidently, Prefect, Dagster, structlog, Sentry, Uptime Kuma, Prometheus/Grafana, orval, reuso de repositórios sem licença.

Custo de tudo o que foi recomendado: **zero** (stdlib, dados CC-BY-4.0 com atribuição, uma devDependency MIT).
