# NBA Analytics Lab

Aplicação em Python (Streamlit) para analisar jogadores e times da NBA, projetar jogos do dia e
acompanhar a qualidade das próprias previsões ao longo da temporada.

> **Importante:** este projeto **não prevê o prêmio de MVP da NBA**. O nome do repositório
> (`NBA_MVP`) é histórico. O foco são projeções de pontos, rebotes e assistências de jogadores,
> probabilidade de vitória e placar de times, sempre com avaliação contra os resultados reais.
> As probabilidades são experimentais e não são recomendação de aposta.

## O que o projeto faz

- **Times:** probabilidade de vitória e placar projetado, com força dos times por Elo
  (com margem de vitória e regressão à média entre temporadas) e modelo Ridge de margem e total
  de pontos. Detalhes em [docs/MODELO_TIMES_ELO.md](docs/MODELO_TIMES_ELO.md).
- **Jogadores:** projeção de PTS, REB e AST por jogo, com intervalos de incerteza, eficiência
  (TS%, eFG%, USG%), mapa de arremessos por zona, defesa e marcações.
- **Jogos e palpites do dia:** capturas pré-jogo preservadas com horário, versão do modelo e
  hash SHA-256, comparadas depois com o resultado real (página **Histórico diário**).
- **Qualidade dos modelos:** validação cronológica, calibração e auditoria dos erros.
- **Atualização diária:** coleta os jogos finalizados do dia anterior e os jogos novos
  ([docs/ATUALIZACAO_DIARIA.md](docs/ATUALIZACAO_DIARIA.md)).

![Fluxo da análise de jogadores](docs/material/Analise_Jogadores_diagrama.png)

## Requisitos

- Python 3.12
- Acesso à internet para coletar dados via `nba_api`
- Windows, Linux ou macOS (os atalhos `.bat` em `windows/` são só para Windows; no resto, use o `Makefile`)

## Instalação e execução

**Linux e macOS** (com `make` e Python 3.12):

```bash
make install    # cria o .venv e instala requirements-dev.txt
make run        # abre o app em http://localhost:8501
```

Sem `make`, os mesmos passos manuais:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt     # use requirements-dev.txt para testes, lint e tipos
python -m streamlit run app.py
```

**Windows:** `windows\INSTALAR_DEPENDENCIAS.bat` instala as dependências e
`windows\INICIAR_PROJETO.bat` (atalho "NBA Analytics Lab") abre, cada um na sua janela, a API (porta 8000) e o site (porta 3000), pulando o que já estiver rodando, e mostra o site no navegador. O app Streamlit antigo abre com `windows\INICIAR_PROJETO.bat --streamlit`. Manualmente: crie o ambiente com
`python -m venv .venv`, ative com `.venv\Scripts\activate` e rode os mesmos comandos pip e streamlit.

Na primeira execução não há dados reais: colete-os pela página **Dados e atualizações**
ou com os scripts abaixo.

## Nova interface: Betting Intelligence (API + web)

Uma segunda interface, em migração gradual a partir do Streamlit (que continua funcionando),
voltada a apostas com valor esperado positivo:

- `src/betting/`: odds, EV, edge, classificação, 11 mercados de props, ratings de times,
  múltiplas com correlação (cópula gaussiana), calibração das probabilidades e Bet Tracker.
- `api/`: FastAPI sobre esse núcleo (`/api/board`, `/api/games`, `/api/players`, `/api/parlay`,
  `/api/bets`, `/api/model/performance`, `/api/odds/refresh`; documentação em `/docs`).
- `web/`: Next.js + TypeScript + Tailwind + shadcn/ui + Recharts, tema escuro, com as páginas
  Overview, Jogos do Dia, Betting Intelligence, Player Props, Painel Props (últimos 10 jogos contra
  a linha, resumo e calculadora), Game Analysis, Parlay Builder,
  Player Explorer, Team Analytics, Model Performance, Bet Tracker e Comparativo (automáticas contra
  o resultado publicado por PropLab e LazyEdge, com uma tela de palpites para cada um, filtrada por data, tipo de aposta, grupo e Over/Under, e a
  LazyEdge Intelligence: as 50 melhores do dia, indicações, odd das casas, selo e resultado da regra de aposta e o que cada tipo de palpite rendeu).

Requer Node.js 20+ além do Python. Em dois terminais:

```bash
pip install -r requirements-api.txt
python -m uvicorn api.main:app --reload --port 8000     # ou: make api

cd web && npm ci && npm run dev                         # ou: make web-install web
```

Abra http://localhost:3000.

| Variável | Onde | Para quê |
|---|---|---|
| `NBA_ODDS_API_KEY` | API | Chave da The Odds API. **Sem ela, nenhuma odd é exibida**: os cards mostram “odd indisponível”, sem EV nem edge, e nenhum palpite passa de “Sem vantagem estatística”. |
| `NBA_SPORTSGAMEODDS_KEY` | API | Opcional: chave da SportsGameOdds, a segunda fonte de odds. Traz cestas de 3, PRA, roubos e tocos na mesma “Consultar odds”. Estes mercados ficam em observação: aparecem no quadro e no Painel Props, mas não entram nas indicações nem nos registros automáticos. Também é a reserva de pontos, rebotes e assistências nos jogos em que a The Odds API falhar (sem crédito, por exemplo). |
| `NBA_PINNACLE_PROPS_KEY` | API e tarefa diária | Opcional (`pinnacle_props_key` em `.streamlit/secrets.toml`): chave grátis do RapidAPI com o preço final da Pinnacle. No dia seguinte aos jogos, até 2 pedidos por dia, grava o preço nos palpites automáticos e nas apostas reais; o Bet Tracker mostra o retorno esperado contra ele. Só mede, não muda os palpites. |
| `NBA_TRACKER_PATH` | API | Banco do Bet Tracker (padrão `data/bet_tracker.sqlite`). |
| `NBA_WEB_ORIGINS` | API | Origens liberadas no CORS e as únicas aceitas em escritas (POST, PATCH, DELETE), separadas por vírgula (padrão `http://localhost:3000,http://127.0.0.1:3000`). |
| `NEXT_PUBLIC_API_URL` | web | Endereço da API (padrão `http://localhost:8000`). |

Como ler os números: a probabilidade exibida é **calibrada** com os 14 dias anteriores (Platt);
EV = p × odd − 1 (descontando a chance de empate na linha); edge = p − 1/odd. A classificação exige
EV e edge mínimos e cai quando o jogador não está confirmado, a linha se moveu ou a amostra é curta.
Confiança estatística mede a solidez da estimativa, não a chance de acerto. Detalhes e limitações
em [docs/EVOLUCAO_PLATAFORMA.md](docs/EVOLUCAO_PLATAFORMA.md).

## Dados e scripts principais

Os dados ficam em `data/` (banco SQLite `data/nba.db`, que **não** é versionado).

| Script | Função |
|---|---|
| `python scripts/sync_current_season.py` | Sincroniza a temporada atual |
| `python scripts/update_daily.py` | Atualização diária (jogos de ontem e de hoje); `make update-data` |
| `python scripts/collect_history.py` | Coleta de histórico de temporadas |
| `python scripts/retrain_models.py` | Retreina os modelos; `make retrain` |
| `python scripts/audit_models.py` | Auditoria de modelos contra jogos ainda não vistos |
| `python scripts/recheck_picks.py` | Repete nos dias novos (desde 27/12/2026) os cortes de palpites já fixados: indicações, Over/Under, estrelas e confrontos; só leitura |
| `python scripts/ml_train.py` | Motor de aprendizado: walk-forward, critérios de promoção e registro de modelos ([docs/ML_MOTOR.md](docs/ML_MOTOR.md)) |

## Testes e qualidade

```bash
make test        # pytest
make lint        # ruff
make typecheck   # mypy
make check       # os três, como no CI
```

Sem `make`: `python -m ruff check .`, `python -m mypy src pages app.py desktop_launcher.py scripts`
e `python -m pytest -q`. No Windows, `windows\EXECUTAR_TESTES.bat` roda os testes.

O workflow `tests.yml` roda os mesmos comandos no GitHub Actions.

## Versão online

O app pode ser publicado de graça no Streamlit Community Cloud em **modo somente leitura**
(`NBA_DEPLOY_MODE=cloud`): o GitHub Actions coleta os dados e publica um pacote no Release
`data-latest`, e o app só o baixa. Sem a variável, o programa local e o executável do Windows
funcionam como sempre. Passo a passo em [docs/PUBLICACAO_STREAMLIT.md](docs/PUBLICACAO_STREAMLIT.md);
fontes a revisar em [docs/TERMOS_DE_USO_DAS_FONTES.md](docs/TERMOS_DE_USO_DAS_FONTES.md).

## Documentação

- [Guia detalhado](docs/GUIA_DETALHADO.md): funcionalidades, páginas e funcionamento interno.
- [Histórico de mudanças](CHANGELOG.md): versões e correções.
- [docs/](docs/): documentos técnicos de cada modelo e processo.
- [Motor de aprendizado](docs/ML_MOTOR.md): memória de previsões, validação walk-forward, promoção e análise de erros.
- [Executável para Windows](docs/EXECUTAVEL_WINDOWS.md): geração e uso do pacote `.exe`.
- [Plano de melhorias](PLANO_DE_MELHORIAS.md): tarefas de organização e qualidade.
- [Arquitetura de publicação gratuita](ARQUITETURA_PUBLICACAO_GRATUITA.md): app online, pacote de dados e checklist.

## Aviso

Dados e previsões têm fins de estudo. Os modelos erram, e a qualidade medida em jogos passados
não garante desempenho futuro.
