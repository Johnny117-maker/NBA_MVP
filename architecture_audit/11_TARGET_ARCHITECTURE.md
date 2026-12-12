# 11 — Arquitetura-alvo (Fase 12, Cenário B — evolutivo)

Princípio: **mesmo stack, menos caminhos paralelos.** Nada de reescrita, nada de tecnologia nova além de uma devDependency. A arquitetura-alvo é o sistema atual com uma fonte oficial por responsabilidade e efeitos colaterais no lugar certo. Realista para um desenvolvedor individual.

## 1. C4 — Containers (alvo)

```mermaid
flowchart TB
    subgraph local[Máquina do usuário]
        web[Next.js :3000 em 127.0.0.1<br/>tipos gerados do OpenAPI]
        api[FastAPI :8000 em 127.0.0.1<br/>GET = só leitura]
        st[Streamlit :8501 em localhost<br/>análises; apostas congeladas]
        mon[Monitor SeasonSync<br/>ingestão + liquidação + registro]
        sched[Task Scheduler<br/>atualização diária + backup diário]
        core[[src/ — serviço único de projeção e decisão]]
        subgraph dbs[SQLite em WAL, helper único de conexão]
            ops[(nba.db · nba_sync)]
            hist[(nba_history · parquets)]
            user[(bet_tracker · predictions · registry)]
            arc[(nba_analysis)]
        end
        art[/data/ml/models/*.joblib + SHA-256/]
        bkp[/backup diário rotativo<br/>pasta sincronizada pelo usuário/]
        logs[/data/logs rotativos/]
    end
    gha[GitHub Actions<br/>coleta + Release + arquivo]
    web -->|JSON tipado| api --> core
    st --> core
    mon --> core
    sched --> mon
    sched --> bkp
    core --> dbs
    core --> art
    user --> bkp
    api & mon & st --> logs
    gha --> core
```

Mudanças em relação a `01` §3: o treino sai do processo da API; GETs deixam de escrever; existe uma só projeção de props; o modelo de produção é um artefato congelado; há backup e log em arquivo.

## 2. Fluxo de inferência (alvo)

```mermaid
sequenceDiagram
    participant T as ml_train.py (manual / agendado)
    participant R as registry.sqlite + models/*.joblib
    participant M as Monitor (SeasonSync)
    participant S as service.player_reading()
    participant A as API / Streamlit / arquivo diário
    T->>R: walk-forward + gates; grava artefato vencedor + hash de código e dados
    M->>R: carrega artefato em produção (sem retreinar)
    M->>S: projeções do dia → estado ml_projections:<dia>
    M->>M: liquidação + registro das previsões (fonte oficial)
    A->>S: player_reading(jogador, mercado, linha, dia)
    S-->>A: média, P(over/under/push), EV, edge, nota — mesmos números em todas as superfícies
```

## 3. Estrutura de diretórios

Somente os movimentos com ganho comprovado; o resto do `src/` fica onde está (mover 100 módulos não paga o custo).

```
src/
  db.py                    NOVO  helper único: connect(path, *, readonly) → WAL, busy_timeout, closing
  betting/
    service.py             player_reading() / game_reading(): fonte única de projeção+decisão
    tracker.py             liquidação oficial (aplica player_id_aliases)
    predictions_memory.py  MOVIDO de ml/tracking.py (é memória de cards, não ML)
  ml/
    registry.py            + caminho do artefato e hashes de código/dados
    inference.py           carrega artefato; sem retreino; constante de estado própria (quebra o ciclo)
  ui/
    round_context.py       MOVIDO de src/ (depende de Streamlit)
    sync_runtime.py        MOVIDO de src/
  logging_setup.py         + RotatingFileHandler
api/
  main.py                  rotas finas; response_model; Literal/date; sem escrita em GET
  schemas.py               CardOut, BoardOut, GameOut…
web/src/lib/
  api-types.d.ts           GERADO por openapi-typescript (CI verifica)
scripts/
  backup_data.py           NOVO  sqlite3.backup de bet_tracker, predictions, registry, nba_analysis
windows/
  PARAR_PROJETO.bat        NOVO
```

Removidos após decisão do dono: `web/src/components/ui/` + dependências órfãs; números exibidos a partir de `prop_model`/`prop_training`/`player_model` (podem ficar como baseline de pesquisa).

## 4. Componentes

| Componente | Tecnologia | Responsabilidade | Depende de | Justificativa | Alternativas | Custo | Prioridade |
|---|---|---|---|---|---|---|---|
| Serviço de projeção | Python (`service.player_reading`) | única fonte de média, P(over/under/push), EV, edge, nota | `markets`, `ml.inference`, `odds`, `grading` | elimina ARCH-01/02/11, FLOW-10 | manter 4 pilhas (A) | 0 | P1 |
| Liquidação oficial | Python (`tracker`) | WIN/LOSS/PUSH/VOID com aliases | `store`, `player_id_aliases` | FLOW-02/03, DB-02 | 4 liquidações | 0 | P1 |
| Registro de previsões | SQLite imutável | 1 linha por (jogo, jogador, mercado, lado, versão), não por variação | `predictions_memory` | FLOW-12 | estado atual | 0 | P2 |
| Monitor | thread `SeasonSync` | ingestão, liquidação, registro, projeção ML diária | fontes, `db.py` | tira escrita dos GETs (BE-02) | APScheduler | 0 | P1 |
| API | FastAPI | rotas finas e tipadas; só leitura em GET | serviço | BE-01..14 | — | 0 | P1 |
| Web | Next.js SPA | apresentação; tipos gerados | API | FE-01..10 | Vite | 0 | P2 |
| Streamlit | Streamlit | análises (defesa, arremessos, temporada, lesões); apostas via serviço único | serviço | cobre o que a web não tem; base da nuvem | aposentar (C) | 0 | P2 |
| Registro de modelos | SQLite + joblib + SHA-256 | política, artefato e hashes; rollback real | `ml_train.py` | ML-01/04 | MLflow | 0 | P1 |
| Persistência | SQLite WAL | 7 arquivos por ciclo de vida | `db.py` | `07` | PostgreSQL | 0 | P1 |
| Identidade | crosswalk sportsdataverse persistido | ESPN↔NBA para jogador e jogo | Release CC-BY-4.0 | DATA-01/02 | casar por nome | 0 | P1 |
| Backup | `sqlite3.backup` + Task Scheduler | cópia diária rotativa dos dados insubstituíveis | stdlib | DB-01/OPS-10 | Litestream | 0 | **P1, primeira ação** |
| Logs | `RotatingFileHandler` | diagnóstico pós-falha | stdlib | OPS-09 | Sentry | 0 | P2 |
| CI | GitHub Actions | testes, coleta, Release; actions por SHA; `main` protegida | — | OPS-01/04 | — | 0 (repo público) | P2 |

## 5. Interfaces

- **Serviço:** `player_reading(player_id, market, line, day) -> Reading` e `game_reading(game_key, market, side, line) -> Reading`, devolvendo um dicionário com o mesmo formato do card atual (sem quebrar o front).
- **API:** contratos Pydantic (`CardOut`, `BoardOut`, `GameOut`, `OverviewOut`) → `/openapi.json` → `api-types.d.ts`.
- **Persistência:** `db.connect(path, readonly=False)`; cada módulo mantém seu SQL (sem camada Repository: KISS).

## 6. Segurança (alvo)

API, Streamlit e Next em 127.0.0.1; CORS + bloqueio de escrita de outra origem (já existe); lock e debounce em `POST /api/odds/refresh` (créditos pagos); token GitHub fine-grained sem fallback para o `gh`; `main` protegida; actions por SHA; nenhum segredo fora de `secrets.toml`/variáveis.

## 7. Testes (alvo)

- Teste de **paridade**: mesma entrada → mesmos números em `/api/board`, `/api/players/{id}` e na função usada pelo Streamlit.
- Teste de **GET sem escrita** (mtime/contagem dos bancos antes e depois).
- Teste de **liquidação com alias** (ID provisório → oficial).
- Teste de **deduplicação de arremessos** com id ESPN e NBA.
- Teste de **contrato**: CI regenera `api-types.d.ts` e falha se houver diferença.
- Teste de **restauração de backup** (abre a cópia e confere contagens).
