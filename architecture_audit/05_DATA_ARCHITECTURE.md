# 05 — Arquitetura de dados (Fase 5)

Fontes: agente `data-engineer` (leitura de código + consultas `mode=ro`) e verificação do coordenador ([verificado]). Nenhum banco foi alterado.

## 1. Pipeline real

```mermaid
flowchart LR
  subgraph Fontes
    CDN[cdn.nba.com liveData<br/>placar / box score]
    ESPN[site.api.espn.com<br/>scoreboard / summary / injuries]
    STATS[stats.nba.com via nba_api<br/>jogos encerrados sem stats]
    SDV_CSV[sportsdataverse Releases CSV<br/>schedule / player_box / crosswalk]
    SDV_PQ[sportsdataverse Releases parquet<br/>player_box 2023-27, pbp, shots, matchups]
    ODDS[The Odds API — paga]
    OPT[balldontlie / api-sports — opcionais]
  end
  CDN & ESPN & OPT --> LP[live_providers.FeedClient<br/>http_cache com TTL, api_usage]
  SDV_CSV --> LP
  LP --> LG[(nba_sync.live_games JSON, 7 dias)]
  LP --> PF[live_store.persist_final<br/>validate_final + prioridade de fonte]
  STATS --> PF
  PF --> NBA[(nba.db games / player_game_stats<br/>ingestion_provenance)]
  PF --> AL[(nba_sync.player_aliases)]
  SDV_PQ --> HS[history_sources.download_asset<br/>sha256 / tamanho] --> PQ[[data/history/*.parquet]]
  PQ --> HN[history_normalize] --> HIST[(nba_history.sqlite)]
  HN --> SHOTS[(nba.db player_shots)]
  PQ --> DS[ml/dataset.load_player_boxes] --> TRAIN[scripts/ml_train] --> REG[(data/ml/registry.sqlite)]
  DS & NBA --> INF[ml/inference.run_projections<br/>link_players ESPN→NBA por nome]
  REG --> INF --> SS[(sync_state ml_projections:dia JSON)]
  ODDS --> OB[(sync_state odds_board:dia JSON)] & OSNAP[(bet_tracker.odds_snapshots)]
  NBA & SS & OB --> API[api/main.py board] --> PRED[(predictions.sqlite)]
  NBA --> AN[(nba_analysis.sqlite snapshots JSON)]
```

| Fonte | Módulo | Frequência | Falha / fallback |
|---|---|---|---|
| cdn.nba.com, ESPN site | `live_providers.py:22-24` | a cada 30 s ou `next_poll_seconds` (`season_sync.py:71-80`) | cooldown de 300 s por provedor, passa ao próximo |
| sportsdataverse CSV | `live_providers.py:131-138` | 1 h em `http_cache` (corpo inteiro, 4–5 MB) | nova tentativa em 300 s |
| stats.nba.com (nba_api) | `season_sync.py:92-130` | só jogos encerrados sem stats | cooldown de 600 s |
| sportsdataverse parquet | `history_sources.py:144-208` | thread a cada 6 h | `catalog.json` como fallback de rate limit |
| The Odds API (paga) | `betting/odds_feed.py`, `api/main.py:512` | sob demanda (POST) | falha parcial mantém cotações antigas |

## 2. Achados

| ID | P | Estado | Achado | Evidência |
|---|---|---|---|---|
| DATA-01 | **P0** (elevado após revisão) | CONFIRMED [verificado] | **Arremessos contados em dobro — já compromete números exibidos** (`shot_quality.py:36`, `shot_storage.py:161` leem sem deduplicar). Correção não depende de crosswalk: o mapa canônico (data, casa, visitante) já existe em `history_normalize.py:207-216`; basta corrigir o import e, com backup e autorização, apagar as linhas com id NBA ausente de `games` que têm gêmea ESPN. `player_shots` tem 355 game_ids `espn:` (62 251 linhas) e 222 ids NBA (39 099 linhas) que não existem em `games`; **as 39 099 linhas NBA têm gêmea idêntica** (data, jogador, período, relógio, x, y) com id ESPN. `game_id_aliases` está vazia. Causa: `history_normalize._import_current_shots` só usa o id canônico se o jogo já estiver em `games`; `INSERT OR IGNORE` não deduplica porque a PK difere. Impacto: volume de arremessos e zonas inflado nos 222 jogos afetados (mapa de arremessos, `shot_features`, `shot_quality`, modelo de zonas). | `history_normalize.py:206-216`; `shot_storage.py:78`; consulta `mode=ro` |
| DATA-02 | P1 | CONFIRMED [verificado parcialmente] | **Três identidades de jogador que não conversam:** `nba_sync.player_aliases` (494, todas ESPN), `nba.db.player_id_aliases` (0) e `ml/inference.link_players` (por nome, em memória, não persistido). `nba.db` tem **8 IDs provisórios negativos em 48 linhas** [verificado]; `predictions.sqlite` tem **40 previsões com `player_id < 0`, 32 ainda pendentes** (recontado após a revisão; eram 8 na primeira consulta — o risco está crescendo). A reconciliação não alcança `player_shots`, `predictions.sqlite`, `nba_analysis` nem `player_aliases`. Reforça FLOW-03: quando o ID oficial chegar, essas previsões podem ser liquidadas como "anulada" para sempre. | `entity_ids.py:15-36`; `inference.py:87-107` |
| DATA-03 | P2 | CONFIRMED | Estado derivado como JSON opaco em `sync_state`: `odds_board:2026-12-10` = 2,4 MB; `odds_board:*` **nunca é podado** (só `ml_projections` é). Escrita "lê-modifica-grava" do blob inteiro, sujeita a corrida. | `inference.py:269-273`; `api/main.py:542-547` |
| DATA-04 | P2 | CONFIRMED | Proveniência por jogo (355/355), mas **sem histórico de correções**: a correção sobrescreve as linhas e faz `INSERT OR REPLACE` na proveniência; payload bruto apagado após 7 dias. LIKELY: jogador removido do box score corrigido permanece com a linha antiga (o upsert não apaga). | `live_store.py:358-385,185,206` |
| DATA-05 | P2 | CONFIRMED | **Duas ingestões do mesmo box score:** CSV → `nba.db` (IDs NBA) e parquet → ML (IDs ESPN, `player_box_2027.parquet`, 9 337 linhas). `stale_teams` existe só para tratar a defasagem entre as cópias. Temporadas anteriores existem **só** nos parquets. | `inference.py:75-84,258-262` |
| DATA-06 | P2 | CONFIRMED | Camadas existem sem fronteira explícita: bruto (parquets com sha256; payload live só 7 dias), normalizado (`nba.db`, `nba_history`), features (só em memória), modelos (`registry`), previsões (`predictions.sqlite` + JSON em `sync_state`), resultados (`prediction_results`, `snapshot_outcomes`). | |
| DATA-07 | P2 | CONFIRMED | Parquet sobrescrito sem versão (`temporary.replace(target)`); `assets` guarda só o último sha; o experimento de ML registra período, não hash do dataset (coerente com ML-04). | `history_sources.py:187` |
| DATA-08 | P2 | CONFIRMED | **Sem backup automático** dos dados que não se reconstroem: `predictions.sqlite`, `bet_tracker.sqlite` (apostas e cotações pagas) e snapshots de `nba_analysis`. Escrita por jogo é atômica (`persist_final` em uma transação). | `serving_bundle.py:55`; `live_store.py:419-454` |
| DATA-09 | P3 | ACCEPTED | Trocas de time tratadas por linha: 5 jogadores com 2 times na temporada; o time está gravado em cada jogo, então o vínculo na data é correto. | |
| DATA-10 | — | ACCEPTED | Integridade básica boa: 0 pares (jogo, jogador) duplicados, 0 jogos duplicados, 0 órfãos, soma de pontos = placar nos 355 jogos, 1 nome por ID. `validate_final` é um bom contrato de qualidade. | `live_store.py:264-306` |

## 3. Suporta histórico + atualização frequente?

Sim, com ressalvas. O volume é pequeno (`nba.db` 31 MB; ~35 mil linhas de box score por temporada). SQLite com WAL atende bem a escrita frequente e pequena. Para o histórico analítico, os parquets já são o formato certo; o custo atual vem de `load_player_boxes` concatenar todos os parquets em pandas (`ml/dataset.py:94`), pesado numa máquina com pouca memória.

| Opção | Quando faz sentido aqui | Decisão |
|---|---|---|
| SQLite (atual) | escrita pequena e frequente; 1 usuário | **Manter** para dados operacionais |
| Parquet + DuckDB | leitura analítica de várias temporadas (projeção de colunas, filtro por temporada sem carregar tudo) | **Avaliar** como leitor dos parquets existentes, sem migrar nada |
| Data lake / distribuído | — | **Rejeitado**: sem volume nem concorrência que justifiquem |

Antes de trocar qualquer motor, a prioridade é **uma fonte por entidade** (DATA-05) e **uma identidade por jogador e jogo** (DATA-01, DATA-02).

## 4. Correções que exigem autorização

DATA-01 e DATA-02 só se resolvem alterando bancos reais (`data/*.db`, `*.sqlite`). Pelas regras do projeto e da auditoria, isso exige backup e aprovação explícita. Nada foi alterado.

## 5. Não verificado

Por que não há proveniência `NBA` apesar do preenchimento via nba_api (commit `c625727`); efeito numérico de DATA-01 em cada página; conteúdo de `experiments.data`; consumo de créditos da Odds API (`api_usage`).
