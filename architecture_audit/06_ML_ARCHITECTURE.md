# 06 — Arquitetura de Machine Learning (Fase 6)

Executado pelo coordenador (não existe agente de ML dedicado no ambiente). Fontes: leitura de `src/ml/*`, `src/prop_training.py`, `src/player_model/`, e consultas **somente leitura** a `data/ml/registry.sqlite` e `data/ml/report.json`.

## 1. Duas arquiteturas de ML convivem

| | Motor novo (`src/ml/`, 1 981 linhas) | Legado (`prop_training` / `prop_model` / `player_model`) |
|---|---|---|
| Dados de treino | box scores ESPN via sportsdataverse, 118 849 linhas, 2022-10-18 → 2026-12-01, 5 temporadas | `nba.db` local + histórico |
| Algoritmos | linear, ridge, poisson, random_forest, gradient_boosting, xgboost (`ml/models.py:34-61`) | XGBoost de contagens + referência Gamma-Poisson; Ridge/XGB em `player_model` |
| Validação | walk-forward de 9 janelas (2024-25 e 2025-26 em 4 janelas de ~2 meses + 2026-27), validação de 8 000 linhas antes de cada teste (`walkforward.py:27,52-63`) | validação temporal própria (`prop_validation.py`) |
| Registro | `data/ml/registry.sqlite`, append-only por gatilhos, eventos candidato/produção/rejeitado/aposentado (`registry.py:36-66`) | pastas `models/props/props-xgb-audit-probability-v4-<hash>`: **JSON nativo do XGBoost + `manifest.json` com `data_hash` SHA-256** (`prop_training.py:276-302`), 4 versões, sem poda (corrigido após a revisão independente; a versão anterior deste relatório dizia "joblib") |
| Quem dispara o treino | manual: `scripts/ml_train.py` (não agendado em nenhum workflow nem .bat) | automático: o monitor diário (`run_daily_analysis` → `ensure_props_bundle`) e `windows/RETREINAR_MODELOS.bat` |
| Quem consome | API/web (`service._ml_projection`) | Streamlit (ao vivo, Oportunidades, Jogadores) e o arquivo diário |

Consequência: as superfícies exibem probabilidades de modelos diferentes (ver ARCH-11 e FLOW-01 em `02`).

## 2. O motor novo: o que está bem feito (verificado)

- **Promoção com critérios estatísticos de verdade** (`registry.py:27-33,90-131`): mínimo de 5 000 linhas de teste, 4 janelas, melhora ≥ 1% de MAE sobre o método atual, vitória em ≥ 75% das janelas, **IC 95% por bootstrap de jogos inteiros** (linhas do mesmo jogo são dependentes) abaixo de zero, Brier ≤ min(método atual, constante), ECE ≤ 0,03 e ausência de variáveis "tardias".
- **Baselines explícitos** (`models.py:22-27`): média da temporada, média recente (10), minutos × taxa e o método atual.
- **Registro imutável** com rollback por evento.
- **Resultado do último treino (2026-12-04, 4 356 s):**

| Mercado | Decisão | MAE candidato vs atual | Melhora | Janelas vencidas | IC 95% da diferença | ECE |
|---|---|---|---|---|---|---|
| pts | produção | 4,581 vs 4,678 | 2,1% | 9/9 | [−0,107; −0,085] | 0,013 |
| reb | produção | 1,897 vs 1,939 | 2,1% | 9/9 | [−0,046; −0,037] | 0,006 |
| ast | produção | 1,342 vs 1,361 | 1,5% | 9/9 | [−0,023; −0,016] | 0,003 |
| pra | produção | 6,001 vs 6,131 | 2,1% | 9/9 | [−0,144; −0,116] | 0,005 |
| fg3m | produção | 0,901 vs 0,912 | 1,3% | 8/9 | [−0,014; −0,009] | 0,005 |
| stl | produção | 0,722 vs 0,738 | 2,2% | 9/9 | [−0,018; −0,014] | 0,005 |
| tov | produção | 0,884 vs 0,916 | 3,6% | 9/9 | [−0,035; −0,030] | 0,005 |
| blk | **rejeitado** | 0,524 vs 0,517 | −1,3% | 2/9 | [+0,005; +0,008] | 0,008 |

Leitura honesta: o ganho é **real e pequeno** (1,3–3,6% de MAE), consistente entre janelas. O sistema rejeitou corretamente o mercado em que o candidato era pior (blk). Isso é evidência de que os critérios funcionam, não de que o modelo gera vantagem contra as casas.

## 3. Achados

| ID | P | Estado | Achado | Evidência |
|---|---|---|---|---|
| ML-01 | P1 | CONFIRMED | **O registro guarda a política, não o modelo.** Em produção, `project_day` retreina todos os 6 algoritmos por mercado a cada dia e escolhe pelo erro na validação (`_fit_policy`). O comentário diz: "Variáveis: as do modelo em produção (o rollback as restaura). Algoritmos e parâmetros: do código." Mudar o código muda o modelo em produção **sem novo registro nem novo teste**, e o rollback não restaura hiperparâmetros. | `ml/inference.py:109-134,205-209` |
| ML-02 | P1 | CONFIRMED | **Treino dentro do processo da API.** A thread `ml-projections` (disparada pelo primeiro `GET /api/board` do dia) baixa box scores e ajusta 6 algoritmos × até 7 mercados sobre ~119 mil linhas. O treino completo de avaliação levou 4 356 s; o custo do ajuste diário não foi medido. Concorre por CPU e memória com a API (a máquina mostrou pouca memória nesta sessão). | `ml/inference.py:245-301`; `report.json.seconds` |
| ML-03 | P1 | CONFIRMED | **A calibração é validada contra a linha da plataforma, não contra linhas de casas.** A docstring admite: "não há linhas de casas históricas". O ECE de 0,003–0,013 vale para `floor(média da temporada) + 0,5`; nas linhas reais das casas (que é onde o EV é calculado), a calibração não foi medida. | `ml/walkforward.py:7-8`; `inference.py:117-121` |
| ML-04 | P2 | CONFIRMED | **Reprodutibilidade parcial.** A semente é fixa (`random_state=7`), mas o experimento não guarda hash dos dados nem do código, e a política é reajustada diariamente sobre dados que mudam. Uma previsão antiga só é reproduzível se os dados daquele dia forem reconstruídos. O id do experimento inclui `uuid4` (não determinístico). | `registry.py:170-173`; `models.py` |
| ML-05 | P2 | CONFIRMED | **O algoritmo escolhido muda de janela para janela** (ex.: pts: ridge, linear, linear, ridge, gb, gb, xgb, linear, xgb). O rótulo gravado na previsão (`ml-pts-xgboost`) descreve só o vencedor daquele dia. Faz sentido como política, mas o desempenho medido é o da política, não de um algoritmo. | `models.gates.selected_by_fold` |
| ML-06 | P2 | CONFIRMED | **Proteção contra vazamento só por nome de variável**: `LATE_FEATURES = {"starter", "team_missing_minutes"}`. É útil, mas não testa se as janelas móveis usam só jogos anteriores. A auditoria de leakage ponta a ponta fica para a fase matemática/ML da auditoria técnica. | `ml/features.py:23-27`; `registry.py:118` |
| ML-07 | P2 | CONFIRMED | **Dois pipelines de treino em produção**, um deles automático e sem os critérios de promoção do motor novo (`prop_training`, retreinado pelo monitor; 4 versões, sem poda). Ironia registrada pela revisão: o legado **já congela** o artefato (JSON + hash dos dados) e o motor novo não. | `models/props/`; `analysis_archive.py:21`; `prop_training.py:276-302` |
| ML-10 | P1 | CONFIRMED (revisão) | **O motor novo só existe na máquina local**: sem `data/ml`, `run_projections` não projeta (`inference.py:258-260`); o runner do Actions, a nuvem e o executável usam o método estatístico. Uma "projeção oficial com ML" só vale em todas as superfícies se o artefato for publicado — de preferência em **JSON do XGBoost com SHA-256 conferido** (formato que o legado já usa), não joblib/pickle, que executa código ao carregar. | `inference.py:258-260`; `.gitignore` |
| ML-08 | P3 | CONFIRMED | **O motor novo não é retreinado automaticamente.** Modelo de 2026-12-04, dados até 2026-12-01; não há agendamento. Aceitável no início da temporada, mas sem alerta de idade do modelo. | grep `ml_train` em `.github`, `windows` |
| ML-09 | — | ACCEPTED (hipótese anterior descartada) | `_player_card` fixa push = 0 quando usa ML. Não é bug: o ML só atende linhas de meio ponto; em linha inteira, `lookup` devolve `None` e o board usa o método estatístico, que calcula o push. | `ml/inference.py:234-243` |

## 4. Isolamento do ML em relação às regras de negócio

Parcial. O ML não conhece odds nem classificação (bom), mas:
- `ml/inference.py:23` importa `betting.service` (ciclo de camadas, ARCH-04);
- `ml/tracking.py` é a memória de previsões dos cards de apostas, não ML;
- a seleção "ML ou método atual" é feita dentro de `service._player_card` (regra de negócio correta no lugar certo).

## 5. Capacidades exigidas pela missão

| Capacidade | Situação |
|---|---|
| Reproduzir previsões antigas | **Parcial** (ML-04): depende de reconstruir os dados do dia |
| Comparar modelos | **Sim**: walk-forward com baselines, IC por bootstrap, Brier, ECE, log loss |
| Rastrear versões | **Sim** nos dois: o motor novo registra a política; o legado registra artefato + `data_hash` no manifest |
| Identificar mudança de desempenho | **Parcial**: `ml/errors.py` e `/api/ml/performance` medem o realizado; sem alerta automático |
| Reverter modelos | **Parcial**: o evento de rollback restaura as variáveis, não os algoritmos (ML-01) |
| Validar antes de promover | **Sim** no motor novo; **não** no legado (ML-07) |

## 6. Ferramentas open source avaliadas

| Ferramenta | Problema que resolve | Benefício real aqui | Complexidade | Custo | Decisão |
|---|---|---|---|---|---|
| scikit-learn | algoritmos, métricas | já usado e suficiente | — | grátis (BSD-3) | **Manter** |
| XGBoost | boosting | já usado; vence só em parte das janelas | — | grátis (Apache-2.0) | **Manter** |
| MLflow | tracking e registry | o registro próprio (264 linhas, append-only, com gates) já cobre o essencial; MLflow traria UI e artefatos, mas um servidor/pasta a mais | média | grátis (Apache-2.0) | **Rejeitar por ora**: resolver ML-01/04 guardando artefato e hash no registro atual é menor |
| DVC | versionar dados e pipelines | os dados vêm de fontes públicas reconstruíveis; um hash SHA-256 do dataset no experimento resolve a rastreabilidade | média (git + cache remoto) | grátis (Apache-2.0) | **Rejeitar**; registrar hash do dataset |
| Optuna | busca de hiperparâmetros | ganho esperado pequeno frente a 1–4% de melhora atual e 73 min por avaliação | baixa | grátis (MIT) | **Avaliar depois**, só se a política se estabilizar |
| Evidently | monitoramento de drift | as previsões e resultados já estão em `predictions.sqlite`; um relatório semanal com pandas basta para 1 usuário | média | grátis (Apache-2.0) | **Rejeitar por ora** |

Licenças citadas de memória do conhecimento do modelo; a Fase 9 (pesquisa open source) deve confirmá-las nas fontes oficiais.

## 7. Recomendações mínimas (não aplicadas)

1. **Congelar o modelo de produção** (ML-01): o `ml_train.py` grava o artefato do algoritmo vencedor + hash do código e do dataset; a inferência carrega o artefato em vez de retreinar. Formato: JSON nativo para XGBoost (como o legado já faz); joblib só para os modelos sklearn e só com artefato local cujo SHA-256 é conferido antes de carregar. Elimina ML-01, reduz ML-02 e torna ML-04 reproduzível.
2. **Tirar o ajuste do processo da API** (ML-02): se o retreino diário for desejado, que rode no monitor ou num script agendado, não no primeiro GET.
3. **Medir calibração nas linhas reais** (ML-03): `odds_snapshots` (12 083 linhas) + `prediction_results` já permitem calcular ECE nas linhas das casas para o período 2026-12-03 → 2026-12-11; repetir à medida que a amostra crescer.
4. **Definir uma pilha oficial por superfície** (ML-07, ARCH-11): decisão do dono do projeto.
5. Alerta simples de idade do modelo (ML-08).
