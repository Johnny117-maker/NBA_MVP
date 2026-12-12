# 10 — Complexidade, cenários e decisões tecnológicas (Fases 10 e 11)

Elaborado pelo coordenador a partir de `01`–`09`. Linhas medidas com `wc -l`; consumidores medidos por grep de imports.

## 1. Análise de complexidade (Fase 10)

### 1.1 De onde vem a complexidade

| Superfície / pilha | Linhas | Para quem |
|---|---|---|
| Streamlit (`app.py`, `pages/`, `src/ui`, `round_context`, `sync_runtime`) | 8 533 | uso local, nuvem somente leitura e executável |
| Web Next.js (`web/src`) | 4 050 | uso local |
| API FastAPI (`api/`) | 855 | web |
| Publicação nuvem/GitHub (`cloud_bootstrap`, `deploy_mode`, `serving_bundle`, `remote_archive`, `result_archive`, `daily_automation` + scripts + UI) | 1 918 | Streamlit Cloud e arquivo de palpites |
| Executável Windows (`desktop_*`, launcher, build/validate) | 1 203 | uso local sem Python instalado |
| Modelos legados de jogador (`prop_model`, `prop_training`, `prop_validation`, `prop_feedback`, `minutes_model`, `player_model/`) | 2 415 | Streamlit e arquivo diário |
| Motor ML novo (`src/ml`) | 1 902 | API |
| Núcleo de apostas (`src/betting`) | 1 870 | API |

**Conclusão:** a complexidade não está em camadas ou abstrações (não há nenhuma desnecessária; ver `02` §4). Ela vem de **quatro formas de entregar o produto a um único usuário** (Streamlit local, Streamlit Cloud, executável, web+API) e de **duas gerações de modelo** que convivem, cada geração servindo uma interface. Nenhum módulo Python está sem consumidor (23 periféricos verificados); o único código morto encontrado é `web/src/components/ui` (~830 linhas).

### 1.2 Classificação

| Componente | Classe | Justificativa |
|---|---|---|
| `src/betting/odds.py`, `grading.py`, `markets.py`, `parlay.py`, `tracker.py` | **ESSENCIAL** | núcleo do produto, puro e testado |
| `src/ml/` (walk-forward, registry, gates) | **ESSENCIAL** | única pilha com critérios de promoção; precisa congelar o modelo (ML-01) |
| `season_sync`, `live_providers`, `live_store`, `store/` | **ESSENCIAL** | ingestão e persistência |
| SQLite (7 arquivos) | **ESSENCIAL** | adequado ao volume (`07`) |
| FastAPI + Next.js | **ESSENCIAL** (interface-alvo) | contratos simples, front sem lógica estatística |
| GitHub Actions (coleta + Release) | **ÚTIL** | grátis; cron não confiável no horário (OPS-03) |
| Streamlit | **ÚTIL, com sobreposição** | tem 17 páginas, várias sem equivalente na web (defesa, arremessos, temporada, lesões, marcações); é a base da nuvem e do executável; sobrepõe a web em palpites/oportunidades com **outro modelo** |
| Modelos legados (`prop_model`, `prop_training`, `player_model`) | **REDUNDANTE** com risco | duplicam `markets`/`ml` (ARCH-01, ARCH-11); o retreino automático não passa pelos gates (ML-07) |
| Cinco mecanismos de captura e quatro de liquidação | **RISCO ARQUITETURAL** | sem fonte de verdade (FLOW-01/02) |
| Executável Windows (PySide6 + PyInstaller) | **ÚTIL / a decidir** | 1 203 linhas + dependência pesada para um usuário que já tem `.venv`; útil só se for distribuir sem Python (o que os termos da NBA desaconselham, `09` §1) |
| Streamlit Cloud + pacote de publicação | **ÚTIL / a decidir** | grátis e somente leitura; depende de manter o Streamlit |
| `web/src/components/ui` + `@base-ui/react`, `class-variance-authority`, `clsx`, `tailwind-merge` | **DESNECESSÁRIO** | sem importadores (FE-06). `shadcn` **fica**: o CSS global o importa |
| `nba.db.team_predictions` / `player_predictions` / `team_advanced_stats` / `model_training_log` | **INVESTIGAR** | vazias localmente; alimentadas por botões do Streamlit (FLOW-01) |
| GET com escrita, lock global, `/api/health` pesado | **RISCO ARQUITETURAL** | BE-01/02/03 |
| Ausência de backup e de log em arquivo | **RISCO ARQUITETURAL** | DB-01, OPS-09 |

## 2. Cenários (Fase 11)

### Cenário A — Conservador
Manter tudo; corrigir só riscos: backup, WAL, log em arquivo, lock nas odds, GETs sem escrita, instalação da API, deduplicar arremessos, crosswalk.
- **Prós:** menor esforço (~1–2 semanas de trabalho de 1 pessoa, estimativa), risco de migração quase nulo.
- **Contras:** as duas interfaces continuam mostrando **probabilidades de modelos diferentes**; quatro pilhas seguem divergindo; a queixa original (recomendações contraditórias) não tem causa estrutural removida.

### Cenário B — Evolutivo (**recomendado**)
Mesmas tecnologias; reorganizar responsabilidades:
1. **Uma projeção oficial de props** (`markets` + `ml` congelado) exposta por uma função de serviço em `src/betting/service.py`; Streamlit, API, arquivo diário e página do jogador passam a chamá-la. Os modelos legados deixam de produzir números exibidos (ficam só como baseline de pesquisa ou são removidos após decisão).
2. **Uma captura e uma liquidação oficiais** (decisão do dono, `02` §5), com aliases aplicados.
3. GETs somente leitura; escrita no monitor ou em POST.
4. Persistência disciplinada sem trocar de banco: helper único de conexão (WAL, timeout, `closing`), `user_version`, backup diário.
5. Contrato API↔front gerado (response models + openapi-typescript).
6. Streamlit **congelado para novas funções de apostas**; continua servindo as análises que a web não tem e a nuvem.
- **Prós:** remove a causa estrutural das divergências; mesmo stack, migração incremental e reversível.
- **Contras:** mais esforço que A (~4–6 semanas, estimativa); exige decisões do dono sobre fonte de verdade e futuro do Streamlit/executável.

### Cenário C — Alternativo
Uma interface só (por exemplo, só Next.js + FastAPI, aposentando Streamlit, executável e nuvem; ou só Streamlit, aposentando web e API), modelo único, eventualmente DuckDB para o histórico.
- **Prós:** menor superfície no longo prazo.
- **Contras:** reescrever 17 páginas Streamlit (ou as 11 rotas web) sem ganho funcional; perde a nuvem gratuita somente leitura (se aposentar o Streamlit); risco alto; nenhuma evidência de que o stack atual seja inadequado.

### Comparação

| Critério | A | **B** | C |
|---|---|---|---|
| Complexidade final | alta (inalterada) | média | baixa |
| Custo financeiro | 0 | 0 | 0 |
| Esforço (estimativa, 1 pessoa) | 1–2 semanas | 4–6 semanas | 2–3 meses |
| Manutenção | difícil (4 pilhas) | moderada | fácil |
| Desempenho | melhora pontual | melhora (sem treino em GET) | semelhante a B |
| Segurança | melhora pontual | melhora | semelhante a B |
| Confiabilidade dos números | **não resolve divergências** | **resolve** | resolve |
| Risco de migração | muito baixo | baixo a médio (incremental) | alto |
| Dependências novas | nenhuma | 1 devDependency (openapi-typescript) | possível DuckDB |

**Escolhido: Cenário B, na versão "B enxuto" proposta pela revisão independente** (ver `12` §0 e `13` §2): mesmo destino, menos código novo — medir a divergência antes de criar o serviço único, congelar o artefato de ML antes de unificar, PRAGMA de WAL + correções pontuais em vez de um helper em 28 arquivos, contratos e mudanças de pasta em P3. A revisão também considera a Etapa 2 subestimada; o esforço total passa a **6–8 semanas** (estimativa). Os priors estatísticos de `prop_model` e `markets` são **idênticos**: a divergência entre superfícies vem do ML, da calibração e de limiares, e seu tamanho **ainda não foi medido**.

 A rejeitado porque mantém a causa estrutural das previsões divergentes, que é o problema que motivou as auditorias. C rejeitado porque não há evidência de inadequação do stack e o custo de reescrita é desproporcional para um desenvolvedor individual.

## 3. Decisões tecnológicas

| Decisão | Escolha | Justificativa (evidência) | Alternativas rejeitadas |
|---|---|---|---|
| Estilo | **Monólito modular** | 1 usuário, ~21 rotas, SQLite local (`03` §4) | Clean/Hexagonal completo, microservices |
| Backend | **Manter FastAPI** | bem usado na essência; faltam contratos e disciplina de efeitos (`03`) | — |
| Frontend | **Manter Next.js** como SPA | sem vantagem concreta em trocar (`04`) | Vite SPA (ganho não paga migração) |
| UI analítica | **Manter Streamlit congelado** para apostas | cobre análises sem equivalente; base da nuvem grátis | aposentar já (C) |
| Banco | **Manter SQLite**, com WAL + backup | consulta mais lenta 144 ms; sem travas observadas (`07`) | PostgreSQL (sem evidência), DuckDB como motor principal |
| Histórico analítico | parquet (atual); DuckDB **só se** lentidão medida | `05` §3 | data lake |
| ML | **sklearn + XGBoost**; registry próprio com artefato joblib + SHA-256 | gates estatísticos já sólidos (`06`) | MLflow, DVC, Evidently |
| Identidade | crosswalk sportsdataverse (estender jogadores, adotar jogos) | já parcialmente usado (`09` §2) | casamento só por nome |
| Contrato | `response_model` + openapi-typescript | `04` FE-01 | orval, cliente gerado completo |
| Agendamento | Task Scheduler + threads + Actions | suficiente (`09` §6) | Prefect, Dagster |
| Observabilidade | `RotatingFileHandler` + health leve | proporcional (`09` §7) | Sentry, Prometheus/Grafana |
| Infra | local + GitHub Actions; sem Docker | `08` §4–5 | Docker, hospedagens free tier |
| Backup | `sqlite3.backup` diário + rotação | stdlib, zero custo | Litestream (avaliar depois) |
| Dependências | lockfile Python | `08` OPS-11 | Docker como solução de reprodutibilidade |

Custo operacional de todas as escolhas: **zero**. Única dependência nova: `openapi-typescript` (MIT, devDependency).
