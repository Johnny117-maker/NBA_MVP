# Auditoria para o motor de aprendizado (Fase 1)

Data: 2026-12-03. Levantamento feito nos bancos locais e no código antes de qualquer mudança.

## Como as previsões são produzidas hoje

| Previsão | Onde | Modelo |
|---|---|---|
| PTS/REB/AST de jogadores (Streamlit, fotografias diárias) | `src/prop_training.py`, `src/analysis_archive.py` | Média bayesiana com encolhimento + XGBoost + modelo de minutos; o peso do XGBoost é escolhido na validação temporal. **Hoje o peso é 0 nos três mercados**: o XGBoost não superou a base bayesiana e não foi promovido. |
| 11 mercados de props (Betting Intelligence) | `src/betting/markets.py` | Média encolhida da temporada + binomial negativa; probabilidade calibrada por Platt nos 14 dias anteriores. |
| Vitória, margem e total | `src/model.py` | Elo + Ridge, com `margin_sigma` e `total_sigma`. |

## O que já é registrado de forma permanente

- `nba_analysis.sqlite/daily_snapshots`: **206 jogos em 30 dias** (29/10 a 03/12). Fotografias pré-jogo
  imutáveis (gatilhos proíbem UPDATE/DELETE) com hash SHA-256, versão e métricas do modelo, features e
  projeção por jogador. Não contêm odds nem linhas de casas.
- `snapshot_outcomes`: **4.227 resultados** de jogadores, conferidos com o box score final.
- `bet_tracker.sqlite/odds_snapshots`: 2.881 cotações, só de hoje (a chave de odds foi configurada hoje).
- `model_training_log`: métricas de cada treino do modelo de pontos.

Os cards da Betting Intelligence (11 mercados, com odds, EV e classificação) **não eram registrados**:
eram recalculados a cada acesso.

## Dados históricos

| Base | Conteúdo |
|---|---|
| `nba.db/player_game_stats` | 6.865 linhas, **só a temporada 2026-27** (20/10 a 01/12) |
| `nba.db/games` | 311 jogos da temporada atual |
| `nba_history.sqlite` | Times, defesa por zona e marcações, também só da temporada atual |

A fonte pública que o projeto já usa (sportsdataverse, ESPN) oferece **box scores de jogadores desde
1994**, com minutos, titularidade, posição, "não jogou" e motivo, placar e adversário. O projeto só
importava a temporada atual.

## Limitações que impedem aprendizado histórico

1. **Volume:** 6 semanas de uma temporada não sustentam validação walk-forward entre temporadas nem a
   detecção de vieses por contexto (back-to-back, retorno de lesão, faixa de linha).
2. **Sem linhas e odds históricas.** Nenhuma fonte gratuita disponível tem linhas de props do passado.
   O ROI histórico não pode ser calculado: só o prospectivo, a partir de hoje.
3. **Sem boletins de lesão históricos com horário.** Status "Questionável" no passado não é
   reconstruível; o retorno de lesão só pode ser inferido por jogos perdidos (dado pós-fato apenas da
   ausência, que é conhecida antes do jogo seguinte).
4. **IDs diferentes:** a ESPN usa `athlete_id`, o banco atual usa o ID da NBA. Há um mapeamento parcial
   em `nba_sync.sqlite/player_aliases` e por nome normalizado.

## Decisões

- **Importar box scores de 2022-23 a 2026-27** da ESPN para uma base de pesquisa própria
  (`data/nba_ml.sqlite`), sem misturar com `nba.db`, para não alterar o comportamento das páginas atuais.
- **Não adicionar dependências.** O scikit-learn cobre Linear, Ridge, Poisson, Random Forest e Gradient
  Boosting. O `HistGradientBoostingRegressor` é o mesmo algoritmo do LightGBM, e o XGBoost já está
  instalado. LightGBM e CatBoost só entram se o boosting existente superar as referências simples.
- **Sem MLflow e sem PostgreSQL.** O registro de experimentos e modelos é feito em SQLite append-only,
  como o resto do projeto. O MLflow exigiria servidor e muitas dependências para um uso local.
- **Agendamento:** reaproveita a atualização diária que já existe (`scripts/update_daily.py` e o
  Agendador do Windows), em vez de APScheduler ou Celery.
- **Os modelos atuais não são substituídos.** Um candidato só é promovido se superar a referência em
  validação temporal fora da amostra (ver `src/ml/registry.py`).

## Correspondência com a estrutura pedida

| Pedido | Implementação |
|---|---|
| `prediction_tracking/` | `src/ml/tracking.py` |
| `feature_engineering/` | `src/ml/features.py` |
| `training/`, `prediction_engine/` | `src/ml/models.py` |
| `backtesting/`, `evaluation/` | `src/ml/walkforward.py` |
| `calibration/` | `src/ml/calibration.py` |
| `ensemble/` | `src/ml/ensemble.py` |
| `error_analysis/` | `src/ml/errors.py` |
| `model_registry/` | `src/ml/registry.py` |
