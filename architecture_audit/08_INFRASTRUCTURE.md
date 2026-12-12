# 08 — Infraestrutura e DevOps (Fase 8)

Fontes: agente `devops-engineer` (leitura de arquivos, `git`, `gh` somente GET, `schtasks`/`Get-ScheduledTask` somente consulta) e verificação do coordenador ([verificado]). Nenhum workflow foi disparado, nada foi instalado ou agendado.

## 1. Como roda hoje

| Peça | Como é executada | Observação |
|---|---|---|
| API | `INICIAR_PROJETO.bat:52` → `uvicorn api.main:app --reload --port 8000` [verificado] | modo desenvolvimento; escuta só em 127.0.0.1 (padrão do uvicorn) |
| Site | `npm run dev` (Next em modo dev) | `NEXT_PUBLIC_API_URL` padrão `http://localhost:8000` |
| Streamlit | `INICIAR_PROJETO.bat --streamlit` | sem `server.address` → todas as interfaces (LIKELY, padrão) |
| Monitor de dados | thread dentro da API ou do Streamlit | **a base local só atualiza com um deles aberto** |
| Atualização diária local | `schedule_daily_update.ps1` criaria tarefa às 07:00/12:00 + logon | **não instalada** (nenhuma tarefa "NBA" encontrada) |
| Coleta na nuvem | GitHub Actions `daily-picks` (cron 2 h) e `data-refresh` (cron 3 h) | repositório **público** → minutos gratuitos |
| Publicação | Release `data-latest` + branch `codex/daily-archive` (157 commits, último 2026-12-12) | Streamlit Cloud lê o Release |

## 2. Achados

| ID | P | Estado | Achado | Correção mínima gratuita |
|---|---|---|---|---|
| OPS-01 | P1 | CONFIRMED | Workflows com `contents: write` e **`main` sem proteção** (API: "Branch not protected", 0 rulesets). O daily-picks escreve via API REST na branch `codex/daily-archive` (`remote_archive.py:30,235,239`); o data-refresh sobrescreve o Release com `--clobber`. Actions fixadas por tag, não por SHA; sem Dependabot. Um job comprometido (instala dependências com faixas abertas) poderia escrever na `main`. | Ruleset na `main` (sem force push nem deleção); actions por SHA; Dependabot só para `github-actions`. |
| OPS-02 | P1 | CONFIRMED [verificado] | O app local publica no GitHub usando, em último caso, o **token pessoal do `gh`** (`gh auth token`, `remote_archive.py:94`), em processo de longa duração (monitor a cada 900 s). Esse token costuma ter escopo `repo` amplo. | PAT fine-grained só com Contents:write neste repositório; remover o fallback do `gh` ou documentá-lo. |
| OPS-03 | P1 | CONFIRMED | **O cron roda muito menos que o declarado:** de 05/12 a 12/12, daily-picks rodou 16 vezes (5 falhas) em vez de ~96; data-refresh 15 em vez de ~64 (~2/dia cada). Falha de 09/12: `NBA: HTTP 403` (stats.nba.com bloqueia IPs de datacenter). A captura "antes das partidas" pode não acontecer em alguns dias. | Documentar; não depender de horário exato; tarefa local como rede de segurança. |
| OPS-04 | P2 | CONFIRMED | `tests.yml` sem `timeout-minutes` (padrão 360) nem `concurrency`. | `timeout-minutes: 20`; `cancel-in-progress`. |
| OPS-05 | P1 | CONFIRMED | Atualização diária local **não instalada**; `data/atualizacao_diaria.log` não existe. | Rodar `windows\AGENDAR_ATUALIZACAO_DIARIA.bat` (decisão do usuário). |
| OPS-06 | P1 | CONFIRMED [verificado] | **Em máquina nova a API não sobe:** `INSTALAR_DEPENDENCIAS.bat:81` instala só `requirements.txt` (sem fastapi/uvicorn), mas `INICIAR_PROJETO.bat:52` sobe o uvicorn; a checagem da linha 27 só testa streamlit e xgboost. Funciona nesta máquina porque a `.venv` já tem os pacotes. | Instalar `requirements-api.txt` no .bat e checar `import fastapi, uvicorn`. |
| OPS-07 | P2 | CONFIRMED | Inicialização e parada frágeis: só verifica se as portas 8000/3000 estão ocupadas (outro programa na 8000 = site falando com a API errada); `--reload` e `next dev` em uso diário; sem script de parada. | Tirar `--reload`; `PARAR_PROJETO.bat` que encerra só os processos do projeto (técnica já usada em `prepare_start.ps1`). |
| OPS-08 | P2 | CONFIRMED (API) / LIKELY (Streamlit, Next) | API sem autenticação, mas só em 127.0.0.1, com CORS restrito e bloqueio de escrita de outra origem. Streamlit e `next dev` provavelmente escutam em todas as interfaces (padrão). | `--server.address localhost`; `next dev -H 127.0.0.1`. |
| OPS-09 | P1 | CONFIRMED | **Sem log em arquivo:** `logging_setup.py:33` só `StreamHandler`; os logs somem ao fechar as janelas. A única exceção (`ATUALIZAR_DIARIO.bat:80`) cresce sem rotação. `/api/health` monta o board inteiro e expõe `tracker_path`. | `RotatingFileHandler` (5 MB × 3) em `data/logs/`; health leve separado. |
| OPS-10 | **P1** | CONFIRMED | Dados do usuário sem backup (mesmo achado de DB-01). Reconstruíveis: base pública (Release `nba-full.tar.gz`, 7,9 MB, sha256) e histórico de palpites (branch de arquivo). **Não reconstruíveis:** apostas, previsões locais, análises locais, segredos. O próprio Release é cópia única (`--clobber`). | Tarefa diária com `sqlite3.Connection.backup()` para pasta sincronizada (ex.: OneDrive) com 14 cópias e teste mensal de restauração; segredos num cofre de senhas. |
| OPS-11 | P2 | CONFIRMED | Dependências Python **não reproduzíveis**: só faixas (`pyyaml>=6` sem teto), sem lockfile; CI e cron instalam versões novas a cada execução. O web tem `package-lock.json` e `npm ci`. | `requirements.lock` gerado da `.venv` validada, usado nos workflows. |
| OPS-12 | P2 | LIKELY | Dependências externas frágeis: plano gratuito da The Odds API (48 créditos/dia, 450/mês segundo `odds_feed.py:5`), stats.nba.com já bloqueia o Actions, ESPN e sportsdataverse não são APIs oficiais. | Documentar; manter os fallbacks e cooldowns existentes. |

Divergência resolvida pelo coordenador: o agente classificou OPS-10 como P0. Foi unificado em **P1** com DB-01, porque P0 nesta auditoria é reservado a falhas que já comprometem cálculos ou a integridade do histórico. A ausência de backup é um risco de perda, não uma falha ativa. A recomendação continua sendo a primeira ação do roadmap.

## 3. Custo do GitHub Actions

Repositório **público**: runners padrão não cobram minutos. Estimativa, caso o repositório vire privado (franquia de 2 000 min/mês): ~1 440 min/mês se o cron rodasse como declarado; ~300 min/mês no ritmo observado (~4 execuções/dia de 1–2,5 min). Em repositório público, workflows agendados podem ser desativados após 60 dias sem atividade (INVESTIGATE: os commits do bot na branch de arquivo provavelmente contam como atividade).

## 4. Docker

**Não recomendado agora.** Exige Docker Desktop + WSL2 (gratuito só para uso pessoal), consome vários GB de RAM numa máquina que já mostrou pouca memória, SQLite com WAL em bind mount do Windows é lento e frágil, e PySide6/PyInstaller não roda em container. O ganho real seria reprodutibilidade, e um lockfile (OPS-11) entrega isso mais barato. Reavaliar só se o projeto for para um servidor Linux.

## 5. Alternativas de execução gratuitas

Os free tiers mudam; confirmar antes de adotar.

| Opção | Custo | Limitações |
|---|---|---|
| **Só local** (.venv + Task Scheduler) | 0 | PC ligado e usuário logado; precisa de logs em arquivo e backup |
| **GitHub Actions como coletor** (atual) | 0 (repo público) | cron atrasa e é descartado; stats.nba.com dá 403; job ≤ 6 h; desativação por inatividade |
| Streamlit Community Cloud (somente leitura via Release) | 0 | hiberna, recursos limitados, disco efêmero, app público |
| Oracle Cloud Always Free | 0 | exige cartão; instâncias ociosas podem ser recuperadas; administrar servidor |
| Render free | 0 | dorme, disco efêmero (SQLite se perde), horas limitadas |
| Fly.io | sem free tier claro para contas novas | não recomendado sem confirmar |

**Recomendação:** manter local + Actions (o modelo atual), corrigindo OPS-05, OPS-06, OPS-09 e OPS-10. Nenhuma hospedagem nova é necessária para um usuário individual.

## 6. Não verificado

Se a Streamlit Cloud está ativa; escopos reais dos tokens (valores não lidos); se Streamlit e Next escutam em 0.0.0.0 nesta máquina (sem `netstat` com os serviços no ar); regras atuais de inatividade e free tiers (sem consulta online); conteúdo exato de `nba-full.tar.gz`.
