# 12 — Plano de evolução (roteiro de migração)

Cenário B, em etapas pequenas, reversíveis e entregáveis uma a uma. Esforços são **estimativas** para 1 desenvolvedor; nada aqui foi executado. Itens marcados 🔒 alteram dados reais ou configuração externa e **exigem autorização explícita** (regras do projeto e da auditoria).

## Andamento (atualizado em 2026-12-13)

| Item | Estado | Commit |
|---|---|---|
| Backup diário (bet_tracker, predictions, registry, nba_analysis) | feito; roda no fim de `ATUALIZAR_DIARIO.bat` | 5789ba9 |
| Instalador com a API | feito | bcd94e1 |
| Log em arquivo com rotação | feito | a98fa75, fa82148 |
| DATA-01: import sem duplicar + autocorreção | feito; 39 099 linhas apagadas de `nba.db` com backup (`backups/2026-12-12-antes-dedup`). A base do Release não tem arremessos | f023db6, 3b229bc |
| Uma atualização de odds por vez | feito | 132f652 |
| Lease do monitor (TTL 30 min com detecção por PID, em vez de renovação) | feito | 1c06af8 |
| Liquidação segue `player_id_aliases` | feito (preventivo: ainda não há alias gravado) | c35328b |
| WAL em `nba.db` e `nba_sync` | feito (operação única, sem código) | — |
| Tarefa diária no Agendador | criada e executada uma vez (código 0) | — |
| Conexões de estado fecham; poda de `odds_board` (7 dias) | feito | 1a383d0 |
| `/api/health` leve | adiado: nada consome a rota | — |
| Liquidação fora dos GETs | **aguarda decisão do dono** (muda quando a aposta aparece fechada) | — |
| FE-03: cor do card segue a probabilidade do lado | feito | 22a416f |
| FLOW-12: registro por versão | **refutado** pela medição: já é 1 linha por versão (ver `02`) | — |
| ML-01: congelar artefato | **substituído**: o registro aprova uma política e o retreino diário é o validado; cada ajuste agora tem impressão digital (dados + código) gravada na versão de cada previsão | 3171108 |
| ML-02: ajuste fora da API | na prática feito: a tarefa diária projeta às 07:00/12:00; a API só ajusta se o dia ainda não tiver projeção | — |
| ML-03: calibração nas linhas reais | medido (`audit/01_CALIBRACAO_LINHAS_REAIS.md`): calibrado até 0,70, mas a casa prevê melhor; painel compara por mercado | dffed6b |
| Revisão de ML (agente ml-architect): jogador trocado não recebe projeção do time antigo; prop com modelo > 70% não vira palpite; painel separa ML × método atual | feito | 65388bb, 8cb799f, 3df0c44, 15286fa |
| Modelo × mercado (agente data-scientist): nenhum motor acrescenta informação ao preço sem margem; `fair_probability` passa a ser gravada | medido; **decisão do dono** sobre usar o EV do modelo | 6a9cffa |
| Platt global aplicado a mercados fora do ajuste | **refutado** pela medição (fora da amostra melhora ou empata em 10 de 11 mercados; fg3m +0,0034, IC cruza 0) | — |

## 0. Ajustes após a revisão independente ("B enxuto") — prevalecem sobre as tabelas abaixo

1. **DATA-01 vira P0 e entra na Etapa 0**: corrigir `history_normalize._import_current_shots` e, 🔒 com backup, apagar as 39 099 linhas duplicadas. **Não depende** do crosswalk de jogos (o mapa data/casa/visitante já existe). Verificar também se `nba-full.tar.gz` do Release carrega a duplicação.
2. **Antes da Etapa 2, medir a divergência** entre superfícies (mesmo jogador, mercado, linha e dia; executado sobre uma **cópia** de `data/`) e criar uma linha de base de paridade e de cobertura de testes nos caminhos a refatorar. Se a divergência for pequena: trocar `prop_model.player_prior` por `markets.player_market_prior` e fazer `/api/players/{id}` reutilizar `_player_card` — sem `player_reading()` novo.
3. **Congelar o artefato de ML (Etapa 3) antes ou junto da Etapa 2**, em JSON do XGBoost com SHA-256; publicar o artefato se a nuvem e o Actions tiverem de mostrar os mesmos números (ML-10). Definir **data de corte** para a troca de modelo nas tabelas imutáveis (`prediction_results`, `daily_snapshots` não guardam versão do modelo).
4. **Sem `src/db.py` em 28 arquivos**: 🔒 PRAGMA de WAL uma vez em `nba.db` e `nba_sync` (cuidado com `deploy_mode`, que troca `sqlite3.connect` em tempo de execução, e com a cópia para o executável via `desktop_seed`) + `closing`/`timeout=15` nos ~4 módulos citados (`store/*`, `shot_storage`, `live_store`).
5. **P3**: openapi-typescript (um teste de chaves no pytest ou `response_model` basta para 1 desenvolvedor) e movimentação de pastas (o ciclo `betting`↔`ml` some movendo só a constante).
6. **Liquidação no monitor** depende de API ou Streamlit abertos: só mover depois da tarefa diária local instalada (OPS-05).
7. **Cobertura muda ao unificar**: o ML atende só linhas de meio ponto e rejeitou `blk`; cards podem sumir ou voltar ao método estatístico.
8. **Prioridades harmonizadas**: backup P1 (DB-01 = OPS-10 = DATA-08; escopo: `bet_tracker`, `predictions`, `ml/registry` **e** `nba_analysis`); lease P1/LIKELY (FLOW-05 = DB-06); aliases P1 (DATA-02, 40 previsões com ID provisório, 32 pendentes); logs P1 (OPS-09).
9. **Esforço total revisado: 6–8 semanas** (estimativa; a Etapa 2 estava subestimada).

## Etapa 0 — Proteger o que não se recupera (P1, ~1 dia)

| Item | Benefício | Esforço | Risco | Depende de | Achados |
|---|---|---|---|---|---|
| `scripts/backup_data.py` (`sqlite3.backup`) + tarefa diária com 14 cópias + teste de restauração | evita perder apostas, previsões e registry | 0,5 d | baixo | — | DB-01, OPS-10 |
| 🔒 Instalar a tarefa de atualização diária local | base atualizada sem abrir a API | 5 min | baixo | — | OPS-05 |
| `INSTALAR_DEPENDENCIAS.bat` com `requirements-api.txt` e checagem de fastapi/uvicorn | instalação nova funciona | 0,5 h | baixo | — | OPS-06 |
| `RotatingFileHandler` em `configure_logging` | diagnóstico pós-falha | 1 h | baixo | — | OPS-09 |

## Etapa 1 — Parar efeitos colaterais e corridas (P1, ~3–4 dias)

| Item | Benefício | Esforço | Risco | Depende de | Achados |
|---|---|---|---|---|---|
| `src/db.py` (WAL, timeout 15 s, `closing`) aplicado nos módulos que abrem conexão | menos travas no Windows | 1–2 d | médio (toca muitos arquivos; mudança mecânica) | — | BE-04/05, DB-04/11 |
| 🔒 Ativar WAL em `nba.db` e `nba_sync` (um PRAGMA persistente) | leitura sem bloquear escrita | 10 min | baixo (o pacote da nuvem já volta para DELETE) | backup feito | DB-04 |
| Liquidação e registro saem dos GETs → monitor / `POST /api/bets/settle` | GETs previsíveis; sem liquidação dupla | 1 d | médio | `db.py` | BE-01/02, ARCH-03 |
| `/api/health` leve | health não dispara treino | 1 h | baixo | — | BE-03 |
| Lock em `refresh_odds`; poda de `odds_board:*` | protege créditos pagos; banco não cresce | 2 h | baixo | — | BE-06, DB-03/07 |
| Renovar `sync_lease` entre etapas de `_run_locked` | sem dois monitores simultâneos | 2 h | baixo | medir duração | FLOW-05, DB-06 |

## Etapa 2 — Uma verdade por responsabilidade (P1, ~2–3 semanas)

| Item | Benefício | Esforço | Risco | Depende de | Achados |
|---|---|---|---|---|---|
| **Decisão do dono:** previsão oficial por superfície, captura e liquidação oficiais | destrava o resto | — | — | — | FLOW-01, `02` §5 |
| `service.player_reading()`; `/api/players/{id}` e Streamlit passam a usá-la | mesmas probabilidades em todas as telas | 3–5 d | médio (muda números exibidos no Streamlit) | decisão | ARCH-01/02/11, FLOW-10 |
| Cor "favorável" do front derivada da probabilidade | card não contradiz o lado | 1 h | baixo | — | FE-03 |
| Liquidação aplica `player_id_aliases` | sem VOID indevido | 0,5 d | baixo | — | FLOW-03, DB-02 |
| Crosswalk de jogos + extensão do de jogadores (persistido, usado também por `link_players`) | identidade única | 2–3 d | médio | medir `match_confidence` | DATA-02, `09` §2 |
| 🔒 Deduplicar `player_shots` (39 099 linhas com id NBA) após backup | mapa de arremessos correto | 0,5 d | médio (dados reais) | crosswalk de jogos | DATA-01 |
| Registro de previsões: 1 linha por versão, não por variação de probabilidade | crescimento controlado | 0,5 d | baixo (tabela é imutável: só muda o que entra) | — | FLOW-12 |

## Etapa 3 — ML reproduzível (P1/P2, ~1 semana)

| Item | Benefício | Esforço | Risco | Depende de | Achados |
|---|---|---|---|---|---|
| `ml_train.py` grava artefato joblib do vencedor + SHA-256 de código e dataset no registry | rollback real; previsões reproduzíveis | 2 d | médio | — | ML-01/04, DATA-07 |
| Inferência carrega o artefato; ajuste sai da thread da API | API leve; modelo só muda após gates | 1–2 d | médio | item anterior | ML-02 |
| Relatório de calibração nas **linhas reais** (`odds_snapshots` × `prediction_results`) | saber se a probabilidade vale onde o EV é calculado | 1 d | baixo | amostra crescendo | ML-03 |
| Modelo legado deixa de alimentar números exibidos | uma só pilha em produção | 1 d | médio | Etapa 2 | ML-07 |
| Alerta de idade do modelo | evita modelo esquecido | 1 h | baixo | — | ML-08 |

## Etapa 4 — Contratos, segurança e limpeza (P2, ~1 semana)

| Item | Benefício | Esforço | Risco | Achados |
|---|---|---|---|---|
| `response_model` + `Literal`/`date` nas rotas consumidas | OpenAPI útil | 1–2 d | baixo | BE-10 |
| openapi-typescript + verificação no CI | deriva de contrato vira erro de CI | 0,5 d | baixo | FE-01/02 |
| Mover `round_context`/`sync_runtime` para `src/ui`; constante de estado para `ml/inference`; `ml/tracking` para `betting/` | quebra o ciclo e o acoplamento com Streamlit | 0,5 d | baixo | ARCH-04/05 |
| 🔒 Ruleset na `main`, actions por SHA, Dependabot para actions, token fine-grained | menor raio de dano | 2 h | baixo | OPS-01/02 |
| `timeout-minutes` e `concurrency` no `tests.yml` | CI previsível | 10 min | baixo | OPS-04 |
| Lockfile Python usado no CI | builds reproduzíveis | 2 h | baixo | OPS-11 |
| Remover `components/ui` e dependências órfãs | menos código morto | 1 h | baixo | FE-06 |
| Hosts em 127.0.0.1 / localhost; tirar `--reload`; `PARAR_PROJETO.bat` | menos exposição e processos órfãos | 2 h | baixo | OPS-07/08 |

## Etapa 5 — Opcional (P3)

Unificar rótulos de mercado e de lado no front (FE-04/07); acessibilidade (FE-10); índices `player_game_stats(game_date)` e contagem no snapshot (DB-09); `user_version` por banco (DB-10); `PRAGMA foreign_keys` (DB-08); decidir o futuro do executável e da nuvem; DuckDB só se lentidão medida.

## Resumo de esforço (estimativa)

| Etapa | Esforço |
|---|---|
| 0 — proteger dados | ~1 dia |
| 1 — efeitos e corridas | ~3–4 dias |
| 2 — uma verdade | ~2–3 semanas |
| 3 — ML reproduzível | ~1 semana |
| 4 — contratos, segurança, limpeza | ~1 semana |
| **Total Cenário B** | **~5–6 semanas** de trabalho focado |

Cada etapa termina com: testes dos arquivos afetados, `ruff`, `mypy`, `tsc`/`eslint` quando tocar o web, e a suíte completa antes de mudanças compartilhadas (regras do `CLAUDE.md`). Custo financeiro: **zero**.
