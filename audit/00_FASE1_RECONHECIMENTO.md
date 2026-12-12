# Fase 1 — Reconhecimento completo

Data: 2026-12-12 · Auditor: Claude (Opus 5.5) · Modo: somente leitura (nenhum arquivo do projeto alterado)

## 1. Estado do repositório

| Item | Valor (verificado) |
|---|---|
| Raiz | `C:\Projetos\NBA_MVP-main` |
| Branch | `main` |
| Commit | `c625727` (2026-12-04 12:00 -03) "Monitor completa resultados pelo nba_api (stats.nba.com)" |
| Sincronia com `origin/main` | 0 atrás / 0 à frente (após `git fetch`) |
| Alterações locais | nenhuma (`git status --porcelain` vazio) |
| Não rastreados relevantes (ignorados) | `.streamlit/secrets.toml`, `data/*.sqlite`, `data/nba.db`, `data/ml/`, `data/history/`, `models/props/`, `.venv/`, `web/node_modules/` |
| Linhas de código rastreadas (src, api, pages, scripts, web/src etc.) | ~37,4 mil |
| Arquivos rastreados | src 136 · tests 86 · web 45 · docs 42 · scripts 22 · pages 17 · api 4 |

Observação: o nome `NBA_MVP` é histórico; o README declara que o projeto **não** prevê o prêmio de MVP.

## 2. Stack real

| Camada | Tecnologia (versão instalada no `.venv` / `web`) |
|---|---|
| Python | 3.12.3 |
| Núcleo estatístico | pandas 2.3.3, numpy 2.5.5, scipy 1.18.1, scikit-learn 1.9.1, xgboost 3.4.1 |
| Coleta | nba_api 1.12.0, requests, ESPN (site.api.espn.com), cdn.nba.com, sportsdataverse (GitHub Releases) |
| API | FastAPI 0.165.1 + uvicorn (`api/main.py`, `api/ml.py`, `api/schemas.py`) |
| UI antiga | Streamlit 1.68.0 (`app.py`, `pages/` 17 páginas, `src/ui/`) |
| UI nova | Next.js 16.5.0, React 19.3.1, TypeScript 5, Tailwind 4, Recharts 3 (`web/`), Node 24.13 local |
| Persistência | SQLite (7 arquivos, ver §5) + parquet (`data/ml/test_predictions.parquet`) |
| Desktop | PyInstaller + PySide6 (`desktop/`, `scripts/build_desktop.py`) |
| CI | GitHub Actions (4 workflows, ver §6) |
| Docker | **não existe** Dockerfile |

## 3. Ferramentas disponíveis para a auditoria

- **Instaladas e utilizáveis:** pytest 8.4.2, pytest-cov 7.1, ruff 0.17.6, mypy 2.4.1, httpx (TestClient), `tsc`, `eslint`, `next` (web/node_modules), `npm audit` (gratuito).
- **Não instaladas (não serão instaladas sem autorização):** bandit, pip-audit, safety, semgrep, vulture, radon.
- **Plugins:** ponytail, superpowers, code-review, feature-dev, security-guidance, playwright, context7, pyright-lsp, typescript-lsp, github (conexão falhou nesta sessão: header de autorização inválido; não necessário, o repo é local).
- **Agentes reais disponíveis:** software-architect, backend-engineer, data-engineer, frontend-engineer, qa-engineer, security-engineer, code-reviewer, database-architect, devops-engineer, system-analyst, general-purpose, Explore. **Não existe** agente "Data Scientist/ML" nem "Quantitative Analyst": essas áreas serão feitas pelo coordenador (eu) e por `general-purpose`, declarando isso nos relatórios.

## 4. Mapa arquitetural

```
                 Fontes externas
  ESPN (scoreboard/summary/injuries) · stats.nba.com (nba_api) · cdn.nba.com
  sportsdataverse (parquet via GitHub Releases) · The Odds API (paga, chave opcional)
  balldontlie / api-sports / rapidapi (opcionais, chaves em secrets)
                          │
          src/season_sync.SeasonSync (thread, poll ~30 s) ── src/live_providers, src/live_store
          scripts/update_daily.py · update_injuries.py · sync_current_season.py
                          │
   data/nba.db (jogos, box score)   data/nba_sync.sqlite (estado, cache HTTP, live_games, odds_board)
   data/nba_history.sqlite (acervo)  data/nba_analysis.sqlite (snapshots diários)
                          │
   ┌──────────────── núcleo estatístico (src/) ────────────────┐
   │ betting/markets.py   prior por jogador (média encolhida + binomial negativa) │
   │ prop_probability.py  distribuição de contagem / dispersão                    │
   │ betting/odds.py      implied, no-vig, edge, EV (com push)                    │
   │ betting/grading.py   classificação (Excelente…Evitar)                        │
   │ betting/service.py   build_board: cards precificados + "readings"           │
   │ ml/*  (dataset ESPN, features, walk-forward, registry, inference, tracking) │
   │ model.py, team_strength.py (Elo + Ridge de times)                            │
   └──────────────────────────────────────────────────────────────────────────────┘
                          │
   api/main.py (FastAPI :8000)  ── /api/board, /api/opportunities, /api/parlay, /api/bets, …
          │                         lifespan inicia SeasonSync se NBA_AUTO_SYNC ≠ 0
          │                         get_board → ensure_projections (thread ML) → build_board
   web/ (Next.js :3000) via web/src/lib/api.ts      Streamlit (app.py + pages/) usa src/ direto
                          │
   data/bet_tracker.sqlite (apostas + odds_snapshots)  data/predictions.sqlite (memória de previsões)
```

### Fluxos identificados (pelo código, não pela documentação)

| Fluxo | Entrada → saída |
|---|---|
| Inicialização (web) | `windows/INICIAR_PROJETO.bat` → uvicorn `api.main:app` + `npm run dev`; `lifespan` liga `SeasonSync` |
| Inicialização (Streamlit) | `streamlit run app.py` (`INICIAR_PROJETO.bat --streamlit`) |
| Ingestão contínua | `SeasonSync._watch` → `run_once` → ESPN/nba_api → `nba.db` + `nba_sync.sqlite` |
| Ingestão agendada | `scripts/update_daily.py` (`daily_update.run_daily_update`), `update_injuries.py`; CI `data-refresh.yml` (cron 3 h) |
| Treino ML | `scripts/ml_train.py` → walk-forward → `data/ml/registry.sqlite`, `report.json`, `test_predictions.parquet` (último treino: 2026-12-04 02:29 UTC) |
| Treino legado | `scripts/retrain_models.py` → `models/props/` |
| Inferência ML | `ml/inference.ensure_projections` (thread, 1×/dia/processo) → `run_projections` → estado `ml_projections:<dia>` em `nba_sync.sqlite` |
| Recomendações | `service.build_board`: prior estatístico → `side_probabilities` → calibração Platt 14 dias → (substituído pela ML se houver modelo aprovado no mercado) → EV/edge → `grading.assess` |
| Registro / liquidação | `_record` → `ml/tracking.record_predictions` (predictions.sqlite); `_settle` → `tracker.settle_bets` + `settle_predictions` |
| Apresentação | `/api/board` → `web/src/lib/api.ts` → `opportunity-card.tsx`, páginas `betting`, `props`, `modelos`, `tracker` |
| Gravação pré-jogo (CI) | `daily-picks.yml` (cron 2 h) → `scripts/generate_daily_archive.py` |

## 5. Bancos de dados locais (contagens lidas em modo `?mode=ro`)

| Arquivo | Tabelas (linhas) | Observação |
|---|---|---|
| `data/nba.db` (31,7 MB) | games 355, player_game_stats 7 820, player_shots 101 350, ingestion_provenance 355; **player_predictions 0, team_predictions 0, team_advanced_stats 0, model_training_log 0** | só a temporada 2026-27 (2026-10-20 → 2026-12-10) |
| `data/nba_sync.sqlite` | live_games 26, sync_state 20, player_aliases 494, http_cache 20, api_usage 6 | estado do board e das projeções ML |
| `data/nba_history.sqlite` | player_matchups 68 303, defense_zones 3 550, team_boxes 710, team_seasons 30 | WAL |
| `data/nba_analysis.sqlite` | daily_snapshots 232, snapshot_outcomes 4 804, remote_result_authority 201 | |
| `data/predictions.sqlite` | predictions 11 934, prediction_results 11 524 | 2026-12-03 → 2026-12-11; 10 103 com linha de casa |
| `data/bet_tracker.sqlite` | bets 34 (25 "apostado", 9 "simulado"), odds_snapshots 12 083 | a chave da Odds API já foi usada |
| `data/ml/registry.sqlite` | experiments 1, models 8, model_events 16 | modelos de 2026-12-04 |

Sinal inicial para a Fase 3 (não é conclusão): na memória de previsões, `pra` tem 395 Under × 139 Over e `fg3m` 345 Under × 83 Over; em `pts`/`reb`/`ast` a divisão é próxima de 50/50.

## 6. CI (GitHub Actions)

| Workflow | Gatilho | O que faz | Permissões |
|---|---|---|---|
| `tests.yml` | push/PR | ruff, mypy (linux+win32), pytest+cov; web: tsc, lint, build | read |
| `daily-picks.yml` | cron `17 */2 * * *` | gera e preserva palpites pré-jogo | contents/issues write |
| `data-refresh.yml` | cron `47 */3 * * *` | atualiza base, publica Release `data-latest` | contents/issues write |
| `desktop.yml` | manual | gera executável Windows | read |

## 7. Configuração e variáveis

- Segredos: `.streamlit/secrets.toml` (existe, ignorado pelo Git). Chaves **presentes por nome** (valores não lidos): `odds_api_key`, `balldontlie_key`, `balldontlie_plan`, `api_sports_key`, `rapidapi_key`, `github_token`, `repository`.
- Variáveis de ambiente usadas: `NBA_DATA_HOME` (raiz dos dados), `NBA_TRACKER_PATH`, `NBA_WEB_ORIGINS`, `NBA_ODDS_API_KEY`, `NBA_AUTO_SYNC`, `NBA_DEPLOY_MODE`, `NEXT_PUBLIC_API_URL`, `GITHUB_TOKEN`.
- Não há `.env` nem `.env.example`.

## 8. Testes existentes e isolamento (para planejar a Fase 10)

- 86 arquivos em `tests/` (CLAUDE.md registra 668 testes em ~5 min). Existe `tests/contracts/`.
- `conftest.py` força `NBA_AUTO_SYNC=0` e zera esperas de retry, mas **não** redireciona `NBA_DATA_HOME`. `test_api.py` troca `DEFAULT_DB_PATH` e `NBA_TRACKER_PATH` por `tmp_path`; outros testes não foram verificados ainda.
- Plano de execução segura: rodar a suíte com `NBA_DATA_HOME` apontando para uma pasta temporária vazia e `NBA_TRACKER_PATH` temporário, de modo que nenhum `data_path()` alcance `data/` real.

## 9. Pontos a investigar nas próximas fases (hipóteses, não achados)

1. `service._player_card`: quando há projeção ML, `push` é fixado em 0.0 — verificar se a ML só projeta linhas de meio ponto e o que acontece com linhas inteiras de casas.
2. "Readings" sem casa: linha = `floor(reference_mean) + 0.5`, mas a probabilidade usa `prior["mean"]` (média ponderada) — divergência entre linha e média pode gerar Under sistemático quando a média recente cai abaixo da média de referência.
3. README afirma "EV = p × odd − 1 (descontando a chance de empate)": conferir contra `odds.expected_value`.
4. Calibração Platt de 14 dias aplicada só ao lado Over e o Under derivado por complemento.
5. Assimetria Under em `pra` e `fg3m` na memória de previsões.
6. Mapeamento jogador ESPN ↔ NBA (`ml/inference.link_players`, `player_aliases`) e time na data do jogo.
7. Treino ML de 2026-12-04 vs base atual (2026-12-10): idade do modelo e critérios de promoção.
8. Tabelas `player_predictions`/`team_predictions` vazias em `nba.db`: código morto ou fluxo quebrado.

## 10. Divergência de regras a registrar

O `CLAUDE.md` do projeto manda commitar e fazer push de toda alteração. A missão desta auditoria proíbe commits e push; prevalece a instrução explícita do usuário. A pasta `audit/` fica **não rastreada** até autorização.
