# Motor de aprendizado (NBA Predictive Learning Engine)

O que já existia está auditado em [ML_AUDITORIA.md](ML_AUDITORIA.md). Este documento explica o que foi construído, como rodar e o que os números querem dizer.

## Peças

| Módulo | Função |
|---|---|
| `src/ml/tracking.py` | Memória de previsões (`predictions.sqlite`, ao lado do `bet_tracker.sqlite`). Toda previsão do board é gravada antes do jogo, com probabilidade, linha, odd, casa e versão do modelo. Triggers do SQLite bloqueiam UPDATE e DELETE. Resultados ficam numa tabela separada e são liquidados pela atualização diária. |
| `src/ml/dataset.py` | Box scores de jogadores da ESPN (sportsdataverse), temporada regular e playoffs desde 2020-21, com ausências registradas. |
| `src/ml/features.py` | Cerca de 100 variáveis calculadas **só com jogos anteriores** (somas acumuladas deslocadas): médias em 3/5/10/15 jogos, minutos, uso, descanso, back-to-back, mando, ritmo e defesa do adversário, e o método atual reproduzido com diferença zero. |
| `src/ml/models.py` | Referências (média da temporada, últimos 10, minutos × taxa, método atual) e algoritmos (linear, ridge, Poisson, random forest, gradient boosting, XGBoost), além de um ensemble com pesos não negativos. |
| `src/ml/calibration.py` | Distribuição (Poisson, binomial negativa ou normal), escolhida por log score; calibração (nenhuma ou Platt; a isotônica saiu porque, ajustada na linha central, distorcia as outras: log loss de 0,549 para 0,676 em pontos, 5 abaixo da linha); Brier, log loss, ECE e curva de confiabilidade. |
| `src/ml/walkforward.py` | Validação walk-forward por mercado. |
| `src/ml/registry.py` | Registro append-only de experimentos e modelos, critérios de promoção e rollback. |
| `src/ml/errors.py` | Prediction Error Intelligence. |
| `src/ml/inference.py` | Projeções do dia nos mercados aprovados, ligadas aos ids da NBA (ver abaixo). |
| `api/ml.py` | `/api/ml/performance` e `/api/ml/errors`. |
| `web/src/app/modelos`, `web/src/app/erros` | Model Performance Center e Error Intelligence. |

LightGBM e CatBoost não foram adicionados: não estão instalados, e o gradient boosting do scikit-learn e o XGBoost cobrem a mesma família de modelos sem acrescentar dependências.

## Como rodar

```bash
python scripts/ml_train.py                  # baixa o histórico que faltar e roda tudo
python scripts/ml_train.py --no-download    # só com o que já está em cache
python scripts/ml_train.py --explorar       # testa uma ideia sem gastar a janela reservada
python scripts/ml_train.py --explorar --markets pts reb --learners ridge xgboost
```

O script grava `data/ml/report.json`, `data/ml/test_predictions.parquet` e `data/ml/registry.sqlite`. A pasta é ignorada pelo git, e a API lê dela (o caminho pode ser trocado com `NBA_ML_DIR`).

## Validação: nada do futuro

Para cada janela de teste (de dois a três meses; a da temporada atual vai até a véspera):

1. **Treino**: todos os jogos anteriores à validação.
2. **Validação**: as 8 000 linhas imediatamente anteriores ao teste. Nela se escolhe o algoritmo, a distribuição, a calibração e os pesos do ensemble.
3. **Teste**: a janela seguinte. As métricas reportadas vêm só daqui.

São 9 janelas: 2024-25 (4), 2025-26 (4) e 2026-27 (1). As variáveis de um jogo nunca usam o próprio jogo nem jogos posteriores; há testes automáticos que alteram o jogo e os seguintes e confirmam que nenhuma variável muda, inclusive as do boletim. A titularidade e os minutos ausentes do time só se conhecem perto do jogo, por isso ficam fora do conjunto de produção (`LATE_FEATURES`). O critério `sem_vazamento` reprova qualquer modelo que as use.

**Faixa de pontos (10–90%):** usa uma dispersão que acompanha o tamanho da projeção (`fit_sized_negbin`). Com a dispersão única, a faixa de quem projeta acima de 25 pontos continha 98% dos resultados de 2026-27; com esta, 87% (o alvo é 80%, e a contagem inteira arredonda para cima). As **chances** de over/under continuam na dispersão única: em 4 771 linhas reais de pontos já liquidadas (04 a 23/12/2026), trocar também as chances levou o Brier de 0,2415 para 0,2437 (IC 95% da diferença: −0,0008 a +0,0054), sem ganho comprovado.

**Linha sintética:** não há histórico de linhas das casas, então a probabilidade de over é medida contra `floor(referência) + 0,5`, onde a referência é a média do jogador na temporada (até 40 jogos). Isso mede a calibração, não a lucratividade: nas linhas reais o modelo ainda perde da casa: log loss de 0,6740 contra 0,6669 de 1/odd, em 7 899 linhas de 58 jogos até 23/12/2026 (IC 95% da diferença: +0,0009 a +0,0132). Contra o preço sem margem, gravado desde 13/12, a diferença é parecida, mas 35 jogos não bastam para concluir. ROI histórico não é calculado, porque exigiria inventar linhas e preços.

## Critérios de promoção (todos obrigatórios)

| Critério | Regra |
|---|---|
| Volume | ≥ 5 000 previsões de teste |
| Janelas | ≥ 4 |
| Melhora mínima | MAE pelo menos 1% menor que o método atual |
| Consistência | Melhor em ≥ 75% das janelas |
| Intervalo de confiança | IC 95% da diferença de erro abaixo de zero (bootstrap por jogo) |
| Log loss | IC 95% da diferença abaixo de zero contra a **melhor** referência nas mesmas linhas: modelo em produção, método atual ou taxa constante |
| Janela reservada | Também melhor nos jogos que nenhuma tentativa anterior viu: ≥ 1 000 previsões e ≥ 50 jogos |
| Calibração (Brier) | ≤ método atual e ≤ probabilidade constante |
| Calibração (ECE) | ≤ 0,03 |
| Sem vazamento | Nenhuma variável tardia |

O que vai para produção é a **política** "treinar todos e usar o melhor na validação", porque é ela que o walk-forward testa de ponta a ponta. Um candidato reprovado fica registrado com o motivo. Promover outro aposenta o anterior, e `registry.rollback(path, mercado)` reativa o anterior. Nenhum registro é apagado.

**Janela reservada:** toda rodada do `ml_train.py` fica registrada, aprovada ou não, e gasta os jogos que viu; a prova da próxima são os jogos depois deles (e depois de 25/12/2026, dia até onde foram os experimentos feitos fora do registro). Para testar uma ideia sem gastar essa prova, rode com `--explorar`: a rodada usa só jogos já vistos, fica registrada e não promove. Quando o candidato muda as variáveis, a rodada treina também as do modelo em produção nas mesmas janelas, o que dobra o tempo do mercado. Um retreino com as mesmas variáveis empata com a produção e não a substitui, e nem precisa: o ajuste é refeito todo dia. As últimas 8 000 linhas (cerca de 8 semanas) ficam só para a validação; em 25/12/2026 o treino terminava em 30/10. Treinar também com elas não melhorou o log loss de assistências nas 9 janelas (−0,0001, IC de −0,0005 a +0,0003).

**O que a janela reservada não garante:** com 50 jogos ela barra quem piora bastante, mas um candidato sem ganho nenhum passa nela cerca de metade das vezes; a prova principal é o intervalo de todas as janelas. Se a ideia veio de um bom resultado em sombra, os jogos são os mesmos e ela não é uma segunda prova. E mudança de algoritmo ou de calibração no código entra no ar no ajuste seguinte, sem passar por estes critérios: meça antes de commitar.

**O que o rollback restaura:** a lista de variáveis gravada com o modelo, que a inferência diária passa a usar. Algoritmos e hiperparâmetros vêm do código; para voltar esses também, é preciso reverter o commit. Se uma variável gravada não existir mais no código, o mercado volta ao método atual e o motivo aparece em `skipped_markets`.

## No board (produção)

`python scripts/ml_predict.py` (também chamado por `scripts/update_daily.py`) roda, para cada mercado **em produção no registro**, a mesma política validada: treina todos os algoritmos com o histórico anterior às últimas 8 000 linhas, escolhe por elas, ajusta ali a distribuição e a calibração, e projeta os jogadores dos jogos do dia. O resultado vai para o estado do banco (`ml_projections:<dia>`): média, intervalo de 10 a 90% e P(over) calibrada para cada linha de meio ponto.

- **Ids**: a ESPN e a NBA usam ids diferentes. A ligação é feita por nome normalizado (sem acento, caixa ou pontuação) mais time. O nome sozinho só vale quando é único; nomes ambíguos ficam sem ligação. Os não ligados aparecem em `unlinked`.
- **Sem boletim oficial**: enquanto o time não tem boletim publicado para o jogo, o jogador usa um segundo ajuste, treinado sem as variáveis do boletim, e o card avisa. Servir o modelo completo sem elas errava 2,7% mais em pontos.
- **Em sombra**: cada previsão grava também duas chances alternativas, que nenhum palpite usa. `shadow_probability` é o motor com a produção recente dos desfalcados do boletim, dispersão por projeção em pontos e calibração em três linhas por jogador. `shadow_hit_probability` é a mistura com o mercado com peso ajustado nas linhas reais já liquidadas (só com 300 linhas em 5 datas). O painel compara as duas com as chances em uso; só trocam de lugar se o IC 95% da diferença de log loss, por jogo, ficar abaixo de zero com pelo menos 50 jogos. Como a tabela é vista todo dia em até 6 comparações, um “Melhor” por sorte aparece em cerca de 1 a cada 5 vezes: espere ele se manter por mais 50 jogos antes de trocar. Nas 9 janelas históricas o motor em sombra ganhou (pontos: log loss de 0,669 para 0,664); nas linhas reais de 04 a 23/12/2026, não houve prova (diferença de +0,003, IC de −0,002 a +0,008).
- **Atualidade**: se o arquivo da ESPN ainda não tem o último jogo de um time que está no `nba.db`, os jogos desse time ficam no método atual (`skipped_games`).
- **Fallback**: mercado sem modelo aprovado, linha inteira, linha fora da grade ou jogador não ligado → método atual.
- **Transparência**: cada card de jogador mostra a origem ("Modelo aprendido" ou "Método atual") e a confiabilidade validada fora da amostra (melhora no MAE, volume, janelas vencidas, ECE). A memória de previsões grava a versão do modelo que fez cada previsão.

## Prediction Error Intelligence

Mede o viés (previsto − real) do candidato em 17 contextos por mercado: back-to-back, mando, retorno de ausência, tendência de minutos, posição, defesa e ritmo do adversário, faixa de linha, início de temporada e jogo decidido. Para cada contexto:

- exige ao menos 300 previsões e 50 jogos; abaixo disso aparece como "Amostra insuficiente";
- calcula o IC 95% e o p-valor por bootstrap de jogos inteiros, e aplica Benjamini–Hochberg para os muitos testes;
- exige um efeito de pelo menos 5% do MAE do mercado;
- testa a correção fora da amostra: o viés é estimado só com janelas anteriores e aplicado na seguinte; só vale se melhorar na maioria delas;
- quando a informação só existe depois do jogo (margem final), o contexto é marcado como não corrigível.

As explicações são hipóteses: correlação não é causa.

## Limitações conhecidas

- Sem linhas históricas, não há ROI, yield ou CLV históricos. Esses números vêm só da memória de previsões, que começou em 04/12/2026, e do Bet Tracker.
- As mesmas 9 janelas já foram vistas em muitas comparações: servem para descartar ideias, não provam que o modelo escolhido repetirá o resultado. A prova são as linhas reais, contra o mercado.
- O boletim oficial de lesões entra com a versão publicada até 17:00 ET ou 1 h antes do jogo; mudanças depois disso não chegam à projeção.
