# 07 — Arquitetura de persistência (Fase 7)

Fontes: agente `database-architect` (PRAGMA, EXPLAIN QUERY PLAN e consultas, todos em `?mode=ro`) e verificação do coordenador ([verificado]). Nenhum banco foi alterado.

## 1. Inventário

| Banco | Tamanho | Journal | Conteúdo principal | Integridade |
|---|---|---|---|---|
| `nba.db` | 30,9 MB | delete | player_shots 101 350, player_game_stats 7 820, games 355 | PKs compostas, 3 índices, **sem FK**; `quick_check` ok |
| `nba_sync.sqlite` | 14,2 MB | delete | http_cache 20 (9,9 MB), sync_state 20, player_aliases 494 | só PKs; freelist 5%; ok |
| `nba_history.sqlite` | 25,8 MB | **wal** | player_matchups 68 303, defense_zones 3 550 | 6 índices adequados; quick_check não rodado |
| `nba_analysis.sqlite` | 33,9 MB | delete | daily_snapshots 232 (**32,2 MB de JSON**, máx. 197 KB), snapshot_outcomes 4 804 | UNIQUE(game_key), gatilhos de imutabilidade; quick_check não rodado |
| `predictions.sqlite` | 11,5 MB | delete | predictions 11 934, prediction_results 11 524 | FK declarada, CHECK, 4 gatilhos, 0 órfãos; ok |
| `bet_tracker.sqlite` | 2,2 MB | delete | bets 34, odds_snapshots 12 083 | CHECKs; sem índice em game_key; ok |
| `ml/registry.sqlite` | 168 KB | delete | experiments 1, models 8, model_events 16 | FKs, CHECK, 6 gatilhos append-only; ok |

Total ≈ 120 MB. `user_version = 0` em todos; `auto_vacuum` desligado; sem fragmentação relevante.

## 2. Achados

| ID | P | Estado | Achado | Correção mínima |
|---|---|---|---|---|
| DB-01 | **P1** | CONFIRMED [verificado] | **Os dados insubstituíveis não têm backup.** `pack_full_data` copia só `nba.db`, `_sync`, `_analysis`, `_history` (`serving_bundle.py:164-173`); `bet_tracker.sqlite` (34 apostas reais), `predictions.sqlite` (11 934 previsões imutáveis) e `ml/registry.sqlite` ficam de fora e são ignorados pelo Git. O Release `data-latest` é base pública reconstruível, não backup do usuário. | Rotina diária com `sqlite3.Connection.backup()` (já usado em `_backup`) desses 3 arquivos para pasta fora de `data/`, com rotação. Sem dependência nova. |
| DB-02 | P2 | LIKELY | Reconciliação de ID reescreve só `nba.db`; `settle_*` não aplica `player_id_aliases` → VOID indevido (mesmo risco de FLOW-03 / DATA-02). Hoje: 0 órfãos; 8 previsões com ID negativo aguardando. | Mapear `player_id` por `player_id_aliases` antes de `resolve`. |
| DB-03 | P2 | CONFIRMED | `odds_board:<dia>` nunca podado (2,43 MB em 2026-12-10). | Mesmo `DELETE ... key < ?` já usado para `ml_projections`. |
| DB-04 | P2 | CONFIRMED | Concorrência sem margem: WAL só em `nba_history`; nenhum `busy_timeout`; 5 s em `store/*`, `shot_storage`, `live_store:225-256`, 15–30 s no resto. Transações medidas são curtas (10–37 ms), então "database is locked" é **improvável com 1 usuário**, mas possível com API + SeasonSync + thread ML + Streamlit escrevendo em `nba_sync`. | `PRAGMA journal_mode=WAL` em `nba.db` e `nba_sync` (o pacote da nuvem já volta para DELETE em `serving_bundle.py:84`); `timeout=15` uniforme. |
| DB-05 | P3 | CONFIRMED | `executescript(SCHEMA)` a cada conexão em 5 módulos; custo irrelevante neste volume. | Opcional. |
| DB-06 | P2 | INVESTIGATE | `sync_lease` (TTL 180 s) não é renovado durante `_run_locked`; um dono vivo perde a trava ao expirar. Dados idempotentes → impacto provável é trabalho duplicado e gasto de cota. Duração real não medida. | Renovar a trava entre etapas ou TTL maior. |
| DB-07 | P3 | CONFIRMED | Atualização perdida em `odds_board` (lê-modifica-grava sem transação). | Lock ou transação `BEGIN IMMEDIATE`. |
| DB-08 | P3 | CONFIRMED | FKs declaradas mas `PRAGMA foreign_keys` nunca ligado (só documentais). Gatilhos impedem DELETE; 0 órfãos. | Ligar em `ml/tracking` e `ml/registry`. |
| DB-09 | P3 | CONFIRMED | Planos de consulta: leituras por chave usam índice; varreduras em `load_market_history` (10 ms), dashboard, `settle_bets`, `line_movements` — baratas no volume atual. A mais lenta: `pending_result_days` = 144 ms, faz `json_array_length` sobre 32 MB de JSON e cresce com a temporada. | Índice em `player_game_stats(game_date)`; coluna com nº de jogadores no snapshot. |
| DB-10 | P3 | CONFIRMED | Migrações ad hoc: só `store/schema.py:164-190` evolui tabela; os outros 8 módulos nunca alteram tabelas existentes. | Padronizar com `PRAGMA user_version` por banco. Alembic não se justifica. |
| DB-11 | P3 | CONFIRMED | `with sqlite3.connect() as c` sem `closing` em `store/*`, `shot_storage`, `live_store`; o próprio `schema.py:196` documenta a trava que isso causa no Windows. | `closing(...)`. |

Integridade entre bancos: IDs que cruzam arquivos (`player_id`, `game_key`, `model_version`) não têm garantia do banco; hoje 21/21 IDs de apostas e 258/258 de previsões existem em `player_game_stats`.

## 3. Sete arquivos fazem sentido?

Sim. A separação segue o ciclo de vida: **voláteis** (`nba_sync`), **reconstruíveis** (`nba.db`, `nba_history`), **imutáveis publicados** (`nba_analysis`), **do usuário e insubstituíveis** (`bet_tracker`, `predictions`, `registry`). Unir `nba_sync` com `nba.db` aumentaria a contenção de escrita. A única fusão defensável é `predictions` dentro de `bet_tracker` (mesmo ciclo de vida e mesmo backup); ganho baixo.

## 4. SQLite × PostgreSQL × DuckDB

| Critério | SQLite (atual) | PostgreSQL | DuckDB |
|---|---|---|---|
| Volume (~120 MB, ≤ 101 mil linhas por tabela) | muito folgado | superdimensionado | folgado |
| Escritas pequenas e frequentes, várias threads/processos | bom com WAL + timeout | ótimo | fraco (um processo escritor, orientado a lote) |
| Leitura analítica com pandas | 10–150 ms medidos | igual | melhor, sem ganho perceptível nesta escala |
| Modo nuvem somente leitura + pacote tar.gz | funciona hoje | exige servidor | exigiria reescrever |
| Custo e operação para 1 desenvolvedor | zero | serviço, backup, upgrade | zero, mas migração inteira |
| Gatilhos de imutabilidade e `backup()` | em uso | equivalentes | parciais |

**Decisão: manter SQLite.** Nenhuma medida indica limite (consulta mais lenta: 144 ms; nenhum erro de trava observado). PostgreSQL não tem evidência que o justifique. DuckDB só como **leitor opcional** dos parquets de `data/history/` (ver `05`), sem substituir nada.

Ordem de ação recomendada: DB-01 → DB-04 → DB-03 → DB-02.

## 5. Não verificado

Tamanho por tabela (`dbstat` não compilado no Python do venv); frequência real de travas (sem logs nem carga concorrente); duração de `_run_locked`; se Streamlit e API rodam ao mesmo tempo na prática; `quick_check` de `nba_history` e `nba_analysis`.
