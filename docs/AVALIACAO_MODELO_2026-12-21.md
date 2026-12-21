# Avaliação do modelo: capturas pré-jogo de 29/10 a 20/12/2026

Avaliação das capturas da branch `codex/daily-archive` contra os resultados conferidos por box score.
Feita em 21/12/2026 com `scripts/evaluate_archive.py`; dados linha a linha em
`reports/avaliacao_props_2026-12-21.csv`.

**Base:** 40 dias, 252 jogos, 5.267 projeções de PTS, 4.641 com o jogador em quadra.
As semanas de 30/11 e 07/12 têm poucas capturas (8 e 4 jogos).

## Resumo

- A projeção de pontos é estável e sem viés, e a faixa P10-P90 está bem calibrada.
- As probabilidades acima de 60% são otimistas demais: perdem de 7 a 11 pontos percentuais.
- Em jogadores com projeção de 25 PTS ou mais, o acerto do lado fica em 52,5%, perto de cara ou coroa.
- O palpite de vencedor com confiança "Alta" acerta 73%.

## 1. Projeção de PTS

| Métrica | Valor |
|---|---|
| Erro médio absoluto | 4,80 PTS (entre 4,3 e 5,2 em todas as semanas) |
| Erro médio só com Bayes (sem XGBoost) | 4,82 PTS |
| Viés (real menos projetado) | +0,02 |
| Resultado dentro de P10-P90 | 78% (alvo 80%) |

O XGBoost quase não reduz o erro em relação à parte bayesiana.

## 2. Calibração das probabilidades

| Chance prevista do lado | Palpites | Acerto real |
|---|---|---|
| 50-55% | 839 | 53,8% |
| 55-60% | 2.417 | 57,0% |
| 60-65% | 832 | 54,4% |
| 65-70% | 402 | 60,2% |
| 70-80% | 145 | 61,4% |

Acima de 60%, a chance prevista deve ser descontada antes de qualquer uso.

**Limite desta medida:** 4.635 dos 4.641 palpites são UNDER contra a linha de referência do próprio
modelo (`floor(bayes) + 0,5`). Essa linha fica abaixo da média de uma distribuição de contagem
assimétrica, o que favorece o under. Ela não é linha de casa de apostas; sem as linhas de mercado
gravadas junto com as capturas, não dá para medir vantagem real contra as casas.

## 3. Por faixa de projeção

| Projeção | Palpites | Erro médio | Acerto do lado |
|---|---|---|---|
| < 10 | 2.411 | 4,1 | 57,5% |
| 10-20 | 1.780 | 5,3 | 55,7% |
| 20-25 | 309 | 6,2 | 52,8% |
| 25+ | 141 | 7,0 | 52,5% |

## 4. Palpites com chance de 60% ou mais, por semana

| Semana | Palpites | Acerto | Previsto |
|---|---|---|---|
| 26/10 | 24 | 66,7% | 61,1% |
| 02/11 | 182 | 62,6% | 65,5% |
| 09/11 | 456 | 55,7% | 66,3% |
| 16/11 | 67 | 56,7% | 61,0% |
| 23/11 | 117 | 60,7% | 63,4% |
| 30/11 | 128 | 59,4% | 65,1% |
| 07/12 | 4 | 25,0% | 61,4% |
| 14/12 | 407 | 53,1% | 64,2% |

## 5. Vencedores dos jogos

252 jogos, acerto do favorito de 64,3%, Brier de 0,218 (chutar 50% dá 0,250).

| Confiança | Jogos | Acerto | Previsto |
|---|---|---|---|
| Alta | 97 | 73,2% | 76,1% |
| Média | 85 | 67,1% | 63,0% |
| Baixa | 70 | 48,6% | 54,2% |

## Mudanças implementadas a partir desta avaliação

1. **Bloqueio de jogadores parados** (`src/analysis_archive.py`, `MAX_TEAM_GAMES_MISSED = 1`): a captura
   deixa de fora quem perdeu 2 ou mais jogos seguidos do time. Nas capturas, mesmo depois do filtro de
   lesões, a taxa de não participação foi de 6% (0 jogos perdidos), 30% (1), 52% (2) e 57-73% (3+).
   Dias sem jogar, sozinhos, não indicam risco: com 4+ dias e nenhum jogo do time perdido, 6,4%.
2. **Recalibração das probabilidades** (`src/prop_feedback.py`, `props-feedback-v3`): Platt ajustado
   nas probabilidades brutas pré-jogo (`over_raw`), com aceite só se Brier e log loss melhorarem nas
   datas posteriores. Antes, a calibração era desligada sempre que o ajuste de média era aplicado.
   Com as capturas até 20/12: PTS adotado (Brier 0,2524 → 0,2483); REB e AST mantidos (ganho abaixo
   do mínimo). `fit_calibration` passou a usar Newton-Raphson em numpy, sem depender da versão do
   scikit-learn.

## Próximos passos sugeridos

1. Recalibrar as probabilidades de props acima de 60% (por exemplo, escala da dispersão ou
   calibração isotônica validada cronologicamente).
2. Gravar as linhas de mercado (The Odds API) junto com cada captura, para medir vantagem real.
   Gasta créditos pagos: precisa de autorização.
3. Investigar por que o XGBoost não melhora o erro em relação ao Bayes.

## Como reproduzir

```bash
git clone --depth 1 --branch codex/daily-archive https://github.com/Johnny117-maker/NBA_MVP.git archive-clone
gh release download data-latest --pattern 'nba-full.tar.gz'   # placares (tabela games de nba.db)
python scripts/evaluate_archive.py --archive archive-clone/archive --db <pasta>/nba.db \
    --output reports/avaliacao_props.csv
```
