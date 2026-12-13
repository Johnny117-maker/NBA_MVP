# Calibração nas linhas reais das casas (ML-03)

Medido em 2026-12-13, somente leitura, sobre `data/predictions.sqlite`: previsões de jogador com odd da The Odds API, já liquidadas (WIN/LOSS). Amostra: **9 676 linhas em 4 dias** (2026-12-03, 04, 10 e 11). Os dois lados de cada linha estão incluídos, por isso o acerto geral é 50% por construção. As linhas não são independentes (mesmo jogo, mesmo jogador, dois lados).

## Resultado

| Grupo | n | Prob. média | Acerto | Brier modelo | Brier casa (1/odd) |
|---|---|---|---|---|---|
| Todas | 9 676 | 0,500 | 0,500 | 0,2420 | **0,2366** |
| ML | 4 806 | 0,500 | 0,501 | 0,2429 | **0,2372** |
| Estatístico | 4 870 | 0,500 | 0,500 | 0,2410 | **0,2360** |

Curva de calibração do modelo (faixa da probabilidade → acerto observado):

| Faixa | n | Prob. | Acerto | Implícita da casa |
|---|---|---|---|---|
| ≤ 0,40 | 1 488 | 0,350 | 0,368 | 0,399 |
| 0,40–0,50 | 3 350 | 0,454 | 0,444 | 0,475 |
| 0,50–0,55 | 1 850 | 0,524 | 0,523 | 0,557 |
| 0,55–0,60 | 1 499 | 0,573 | 0,600 | 0,611 |
| 0,60–0,65 | 921 | 0,622 | 0,626 | 0,654 |
| 0,65–0,70 | 381 | 0,671 | 0,656 | 0,676 |
| > 0,70 | 187 | 0,740 | **0,604** | 0,684 |

Palpites com EV > 5%: n = 2 778, acerto 41,2%, **ROI −3,8% ± 4,4%** (IC 95%, 1 unidade por palpite, sem ajuste para correlação).

## Leitura

1. **O modelo está calibrado** até 0,70: a probabilidade dita bate com a frequência observada. Acima de 0,70 está confiante demais (n pequeno).
2. **A casa prevê melhor que o modelo**, nos dois motores, mesmo usando 1/odd com a margem embutida — o que favorece o modelo na comparação.
3. **Não há evidência de vantagem**: os palpites de EV positivo tiveram ROI negativo, com intervalo que inclui zero. O EV calculado pelo modelo não se confirmou nesta amostra.
4. Quatro dias e linhas correlacionadas: a conclusão é provisória. A página de ML (desempenho prospectivo) passa a mostrar o Brier do modelo e o da casa por mercado, para acompanhar com mais dados.

Consulta reproduzível: junção `predictions` × `prediction_results`, `bet_type='player'`, `odds IS NOT NULL`, `outcome IN ('WIN','LOSS')`.

## Modelo × mercado sem margem (agente data-scientist, 2026-12-13; números-chave conferidos pelo coordenador)

Seleções pareadas (Over e Under da mesma linha e casa, último registro antes do jogo), probabilidade justa = no-vig do par. Só a Bovada grava os dois lados com frequência: na prática a comparação é contra ela (margem mediana 6,7%).

| Motor | n | dias | Brier mercado | Brier modelo | β mercado [IC95] | β modelo [IC95] |
|---|---|---|---|---|---|---|
| Estatístico | 1 690 | 4 | 0,2295 | 0,2365 | +0,93 [+0,44; +1,42] | +0,25 [−0,82; +1,32] |
| ML | 1 535 | 2 | 0,2307 | 0,2369 | +1,13 [+0,59; +1,67] | −0,18 [−0,89; +0,53] |

(Regressão logística y ~ logit(p_mercado) + logit(p_modelo), erros robustos por jogo.)

- Fora da amostra (deixando um dia de fora, bootstrap por jogo), o modelo sozinho é pior que o mercado (estatístico: +0,0070 [+0,0009; +0,0134]); misturas empatam com o mercado e nunca melhoram com IC abaixo de zero. Peso ótimo do modelo w ≈ 0,1 com IC incluindo 0.
- Quanto mais o modelo discorda da casa, pior: diferença > 10 p.p. → Brier +0,018 [+0,002; +0,031] (estatístico). Os palpites de "alto EV" estão justamente aí. EV > 5% escolhendo Over: ROI −12,4% ± 11,1% (estatístico, 498).
- Nenhum dos 26 subgrupos testados bate o mercado (alfa de Bonferroni 0,0019).
- Para detectar 2 p.p. de vantagem real: ~8 000 apostas independentes (estatístico), ~16 000 (ML, com efeito de desenho por jogo) — semanas de rodadas completas.

**Conclusão:** nestes dados nenhum dos dois motores acrescenta informação ao preço da casa; o EV calculado com a probabilidade do modelo não deve orientar apostas. A partir de 2026-12-13 a memória de previsões grava `fair_probability` de cada seleção, para repetir esta medição sem depender do pareamento.
Script: `scratchpad/ds/model_vs_market.py` (fora do repositório; ~4 min, seed 7).
