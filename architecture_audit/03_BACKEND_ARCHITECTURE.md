# 03 — Arquitetura do backend (Fase 3)

Fontes: relatório do agente `backend-engineer` (somente leitura) + verificação direta do coordenador.
Linha marcada **[verificado]** = conferida pelo coordenador no código, além do agente.

## 1. Resumo

O backend é um **monólito modular** em Python: FastAPI fino (`api/`, 855 linhas, 21 rotas) sobre uma biblioteca de domínio (`src/`). O estilo está certo para o tamanho do projeto. Os problemas reais não são de "padrão arquitetural", e sim de **efeitos colaterais e concorrência**: rotas GET que treinam modelo, fazem backtest e gravam em SQLite, tudo sob um lock global, enquanto threads de sincronização escrevem nos mesmos bancos sem WAL.

## 2. Achados

| ID | Prior. | Estado | Achado | Evidência |
|---|---|---|---|---|
| BE-01 | P1 | CONFIRMED [verificado] | Lock global do board (`_board_lock`, um só para todos os dias) segura liquidação, treino do modelo de times (`train_models`), backtest de calibração e gravações. Todas as rotas que passam por `get_board` ficam em fila. | `api/main.py:108-115`; `service.py:96-98` (`train_models`), `:153-154` (`probability_backtest` + `set_state`) |
| BE-02 | P1 | CONFIRMED | GETs com escrita: `_settle_finished` grava em `bet_tracker.sqlite` e `predictions.sqlite` a partir de `GET /api/bets`, `/api/bets/metrics`, `/api/overview`, `/api/ml/performance` e de todo rebuild; `build_board` liquida **de novo** (`service.py:422`) e registra previsões (`:583`). | `api/main.py:112,153,379,439`; `api/ml.py:186` |
| BE-03 | P1 | CONFIRMED [verificado] | `/api/health` chama `get_board()`: a checagem de saúde executa o trabalho mais caro da API. | `api/main.py:127-129` |
| BE-04 | P2 | CONFIRMED [verificado] | SQLite sem WAL (só `history_store.py:27` liga WAL) e `timeout` heterogêneo (15 s em parte, padrão de 5 s em `store/games.py` e outros); `executescript(SCHEMA)` a cada conexão em `live_store`, `tracker`, `tracking`. | grep `journal_mode` |
| BE-05 | P2 | CONFIRMED | `with sqlite3.connect(...) as c` só faz commit, não fecha a conexão; padrão usado em `store/games.py` e `live_store.py`. Em `tracker.py:68` e `main.py:497` usa-se `closing(...)` corretamente. | idem |
| BE-06 | P2 | CONFIRMED [verificado] | `refresh_odds` lê, filtra e regrava `odds_board:<dia>` sem lock: dois refresh simultâneos perdem cotações e **gastam créditos pagos em dobro**. | `api/main.py:540-547` |
| BE-07 | P2 | CONFIRMED | `_team_metrics` (rota de desempenho) treina o modelo de times de novo; o cache tem como chave o mtime de `nba.db`, que o sync altera com frequência. | `api/main.py:474-488`, `service.py:64` |
| BE-08 | P2 | CONFIRMED [verificado parcialmente] | Regras de negócio nas rotas, contrariando a docstring de `api/main.py:4`: `/api/players/{id}` recalcula probabilidade (linha `floor(mean)+0.5`, Platt, under=1−over−push) **sem o modelo de ML** usado no board; `leaders` repete `player_profile`; `add_bet` repete regra do tracker; `model_performance`, `refresh_odds`, `api/ml.py` agregam métricas. | `api/main.py:262-296` [verificado], `229-256`, `386-412`, `446-551` |
| BE-09 | P2 | CONFIRMED | SQL direto na API: `main.py:491-508` duplica `store/predictions.read_model_training_log`; `api/ml.py:119-123` consulta o registry. | |
| BE-10 | P2 | CONFIRMED | FastAPI subutilizado: 1 `response_model` em 21 rotas; `market`, `kind`, `min_grade`, `day` validados à mão em vez de `Literal`/`date`; `clean()` existe porque as rotas devolvem tipos NumPy. | `api/main.py:94-100,227,261,315,377` |
| BE-11 | P3 | CONFIRMED [verificado] | `PATCH`/`DELETE /api/bets/{id}` respondem sucesso para id inexistente (sem checar `rowcount`); `ParlayIn.max_legs` vem do cliente. | `tracker.py:102-118` |
| BE-12 | P3 | CONFIRMED | Falhas silenciosas: `except (ValueError, KeyError)` sem log em `_team_metrics` e `team_predictions`. | `api/main.py:482`, `service.py:99,115` |
| BE-13 | P3 | CONFIRMED | Caches globais sem limite (`_board_cache` acumula dias); `?refresh=true` deixa qualquer cliente forçar rebuild; `service._CACHE` e `api/ml._cache` sem lock. | `api/main.py:82,114,142` |
| BE-14 | P3 | CONFIRMED | `api/ml.py:184` importa `_settle_finished` de `api.main` dentro da função: serviço na camada errada. | |

## 3. Respostas às perguntas da missão

1. **O FastAPI é usado adequadamente?** Parcialmente. Rotas `def` síncronas estão certas para pandas/SQLite (threadpool). Faltam contratos (response models, `Literal`, `date`), injeção (`Depends`) e um handler para erros de SQLite. O middleware anti-escrita de outra origem é bom e testado.
2. **Regras de negócio nas rotas?** Sim, em ~8 rotas (BE-08). A mais grave é `/api/players/{id}`, que produz probabilidade diferente da do board para o mesmo jogador e linha.
3. **Serviços duplicados?** Sim: treino do modelo de times (2×), liquidação (2× por rebuild), leitura do log de treino (2×), perfil de jogador (2×).
4. **Acoplamento API ↔ banco?** Baixo, mas existe (BE-09). A maior parte do acesso passa por `src/`.
5. **Serviços testáveis isoladamente?** O domínio sim (`tests/test_betting.py` testa funções puras e `tmp_path`). A API exige monkeypatch de três caches e de caminhos globais (`tests/test_api.py:104-111`): sinal de estado global escondido.
6. **Preparado para crescer?** Para um usuário local, sim. O gargalo previsível é concorrência SQLite + lock global, não falta de camadas.
7. **Separar serviços?** Não. Não há evidência de escala, equipes ou deploy independente; separar pioraria a concorrência no SQLite.

## 4. Estilo arquitetural

| Opção | Adequação | Motivo |
|---|---|---|
| **Monólito modular (atual)** | **Recomendado** | 1 usuário, 1 processo de API, ~21 rotas, SQLite local. Basta disciplinar as fronteiras. |
| Clean Architecture | Rejeitado | Introduziria interfaces e camadas sem segundo implementador; aumenta código sem resolver os problemas reais. |
| Hexagonal | Rejeitado como padrão completo | A única ideia útil (adaptadores para fontes externas) já existe de forma leve em `live_providers`. |
| Microservices | Rejeitado | Sem justificativa de escala; multiplicaria escritores no mesmo SQLite. |

## 5. Correções mínimas propostas (não aplicadas)

1. GETs somente leitura: liquidação e registro passam para o loop do `SeasonSync` (já roda a cada ~30 s) ou para POST explícito. Remove BE-02, reduz BE-01.
2. `/api/health` sem rebuild (BE-03).
3. Um helper único de conexão SQLite (`WAL`, `busy_timeout`, `closing`) reutilizado pelos módulos (BE-04/05).
4. Lock em `refresh_odds` (BE-06): protege créditos pagos.
5. `/api/players/{id}` reutiliza a mesma função de leitura do board, incluindo ML (BE-08).
6. `Literal`/`date` nos parâmetros e `response_model` nas rotas consumidas pelo front (BE-10).

## 6. Não verificado

Tempo real de `build_board`, `train_models` e `probability_backtest`; ocorrência real de "database is locked" (logs não lidos); tamanho do threadpool (padrão do anyio, não configurado no repo).
