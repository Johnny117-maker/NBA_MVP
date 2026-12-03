# Evolução da plataforma: diagnóstico e plano

Data do diagnóstico: 2026-12-03. Base analisada: `main` em `48b407d`, sincronizada com o GitHub.

## 1. Arquitetura atual

| Camada | O que existe | Onde |
|---|---|---|
| Interface | Streamlit, 17 páginas + `app.py` | `pages/`, `src/ui/` |
| Dados | 4 bancos SQLite: jogos/estatísticas (`nba.db`), estado e cache (`nba_sync.sqlite`), acervo de análises (`nba_analysis.sqlite`), histórico (`nba_history.sqlite`) | `src/store/`, `src/live_store.py`, `src/history_store.py` |
| Coleta | `nba_api`, ESPN (agenda e lesões), API-Sports, balldontlie, The Odds API (opcional, por chave) | `src/nba_client.py`, `src/live_providers.py`, `src/optional_feeds.py`, `src/injuries.py` |
| Modelos de time | Elo + Ridge de margem (probabilidade de vitória) e de total de pontos | `src/model.py`, `src/team_strength.py` |
| Modelos de jogador | Minutos, pontos (regressor direto + cadeia FGA × TS%), rebotes, assistências, com intervalos | `src/player_model/` |
| Probabilidade de props | Binomial negativa por jogador (taxa por minuto × minutos esperados), também ao vivo | `src/prop_model.py`, `src/prop_probability.py` |
| Validação | Walk-forward, Brier e log loss das probabilidades de props, auditoria de vazamento | `src/player_model/evaluation.py`, `src/prop_validation.py`, `scripts/audit_models.py` |
| Publicação | Pacote somente leitura para o Streamlit Cloud, executável Windows | `src/serving_bundle.py`, `desktop/` |

Tecnologias: Python 3.12, pandas, NumPy, scikit-learn, XGBoost, SciPy, Plotly, Streamlit. 591 testes, ruff e mypy no CI.

## 2. Como as probabilidades e os palpites são feitos hoje

- **Vitória:** margem prevista por Ridge, convertida em probabilidade por uma Normal com o desvio do holdout (`margin_sigma`). Brier e log loss são medidos.
- **Props (PTS, REB, AST):** `player_prior` estima taxa por minuto (60% últimos 5 jogos, 40% temporada) e minutos esperados. A contagem segue uma binomial negativa com dispersão estimada dos últimos 20 jogos. Brier das probabilidades de pontos: 0,195 (0,25 seria cara ou coroa).
- **Seleção (`opportunity_candidates`):** a linha é **sintética**, `floor(média de referência) + 0,5`, e os candidatos são **ordenados pela probabilidade**. Não há odd, EV nem edge.
- **Odds:** `fetch_market_quotes` consulta a The Odds API só para PTS/REB/AST, sob demanda, e só se `NBA_ODDS_API_KEY` estiver definida. Neste computador a chave **não está configurada**.

## 3. Problemas identificados

1. Palpites ordenados por probabilidade, não por valor esperado. Uma probabilidade alta contra uma linha sintética não é uma oportunidade.
2. Sem odds reais não há EV. A interface nova precisa dizer isso explicitamente, nunca preencher com valores inventados.
3. Mercados limitados a PTS/REB/AST, embora o banco tenha `stl`, `blk`, `tov` e `fg3m`.
4. Sem mercados de jogo (moneyline, spread, total) comparados com odds.
5. Sem construtor de múltiplas nem tratamento de correlação.
6. Sem registro de apostas e resultados (ROI, yield, CLV).
7. Ritmo e eficiência por posse não existem: `team_advanced_stats` está vazia e o "rating defensivo" é pontos sofridos por jogo.
8. Interface presa ao Streamlit, com regra de negócio misturada à tela (`src/ui/live.py` filtra e ordena).
9. Dados por período (1º tempo, 1º quarto) não existem no banco.

## 4. Arquitetura proposta

```
src/            núcleo existente (modelos, coleta, banco) — mantido
src/betting/    NOVO: matemática de apostas e seleção, sem interface
  odds.py         probabilidade implícita, remoção de margem, edge, EV
  markets.py      11 mercados de props + mercados de jogo
  grading.py      classificação (Excelente → Evitar) e confiança estatística
  parlay.py       múltiplas com correlação (cópula gaussiana)
  team_ratings.py posses, ORtg, DRtg, Net, Pace a partir do box score
  tracker.py      Bet Tracker (SQLite) e métricas
  service.py      monta os cards do dia
api/            NOVO: FastAPI + Pydantic, só expõe src/betting e src/
web/            NOVO: Next.js + TypeScript + Tailwind + Recharts + Lucide
pages/, app.py  Streamlit mantido como ferramenta interna
```

**Banco:** fica em SQLite. É um app de um usuário, com executável Windows e pacote somente leitura na nuvem; o PostgreSQL exigiria um servidor sem ganho hoje. O Bet Tracker ganha um arquivo próprio (`data/bet_tracker.sqlite`), fora do pacote publicado. A camada `src/betting/tracker.py` isola o SQL, então migrar para PostgreSQL depois troca só esse módulo.

**Regras de honestidade dos dados:**
- Sem odd real: o card mostra "Odd indisponível", EV e edge ficam vazios e a classificação máxima é "Sem vantagem estatística".
- Edge acima de 15 pontos percentuais é tratado como suspeito (quase sempre erro de dado ou de modelo) e rebaixado.
- Jogador Questionable, Doubtful ou sem boletim de lesões recente recebe alerta e não pode ser "Excelente".
- Confiança estatística (tamanho da amostra e estabilidade) é exibida separada da probabilidade.
- 1º tempo e 1º quarto aparecem como "não suportado: sem dados por período".

## 5. Plano de migração

| Fase | Entrega | Risco |
|---|---|---|
| 1 | Este diagnóstico | — |
| 2 | Design system no `web/` (tokens, componentes, navegação) | baixo |
| 3 | `src/betting/` + API FastAPI, com testes | médio |
| 4 | Frontend Next.js consumindo a API | médio |
| 5 | Betting Intelligence: cards ordenados por EV com classificação | médio |
| 6 | Mercados extras, jogo, correlação e múltiplas | alto |
| 7 | Bet Tracker e Model Performance | médio |
| 8 | Testes de ponta a ponta e correções | — |
| 9 | README, dependências e execução | baixo |

O Streamlit continua funcionando em todas as fases; nenhuma página existente é removida.
