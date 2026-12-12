# 13 — Parecer final da arquitetura

Data: 2026-12-12 · Commit auditado: `c625727` · Auditoria somente leitura: nenhum arquivo do projeto, banco, configuração ou dependência foi alterado; nenhum commit ou push.
Equipe: coordenador (Chief Architect, ML e consolidação) + agentes reais `software-architect`, `system-analyst`, `backend-engineer`, `frontend-engineer`, `data-engineer`, `database-architect`, `devops-engineer`, `general-purpose` (pesquisa open source) e `code-reviewer` (revisão independente). Não existiam agentes de "ML Architect" nem de "Open Source Researcher"; essas funções foram cobertas como indicado.

## 1. Respostas objetivas

1. **A arquitetura atual é boa?** O núcleo é bom: monólito modular sem abstrações desnecessárias, matemática de odds centralizada, critérios de promoção de ML estatisticamente sólidos, frontend sem lógica estatística, integridade básica dos dados correta. O que está ruim é a **governança das responsabilidades**: várias fontes de "previsão oficial", leituras com efeito colateral e dados do usuário sem backup.
2. **Está excessivamente complexa?** Sim, mas não por sofisticação: por **duplicação de entregas** (Streamlit local, Streamlit Cloud, executável, web+API) e **duas gerações de modelo** convivendo. Não há camada ou padrão a remover.
3. **Existem tecnologias desnecessárias?** Poucas: `web/src/components/ui` e dependências órfãs (`@base-ui/react`, `class-variance-authority`, `clsx`, `tailwind-merge`; `shadcn` fica, o CSS o usa). O executável (PySide6/PyInstaller) é questionável para um usuário com `.venv`, decisão do dono.
4. **O monólito modular é suficiente?** Sim. Microservices, Clean ou Hexagonal completos foram rejeitados com justificativa (`03` §4).
5. **FastAPI e Next.js são boas escolhas?** Sim. Faltam contratos (`response_model`) e disciplina de efeitos colaterais; nenhuma vantagem concreta em trocá-los.
6. **SQLite ainda é adequado?** Sim. ~120 MB, consulta mais lenta medida 144 ms, nenhuma trava observada. Precisa de WAL em dois bancos, timeouts uniformes e backup.
7. **Existe necessidade de PostgreSQL?** Não há evidência.
8. **O pipeline de ML está bem separado?** Parcialmente. Validação e promoção são exemplares; mas a produção retreina diariamente dentro do processo da API, o registro guarda a política e não o modelo, e o motor novo só existe na máquina local (ML-01, ML-02, ML-10).
9. **Quais ferramentas open source realmente agregariam valor?** `sqlite3.backup` (stdlib) + Task Scheduler; o crosswalk do sportsdataverse (estender o de jogadores, que já é usado parcialmente; o de jogos é opcional após a correção de DATA-01); `RotatingFileHandler` (stdlib); JSON nativo do XGBoost + SHA-256 para congelar o modelo; openapi-typescript só como P3. Custo: zero.
10. **Manter:** FastAPI, Next.js, SQLite, parquet do sportsdataverse, nba_api, scikit-learn, XGBoost, o registry próprio com gates, `betting/odds`, `grading`, `parlay`, `tracker`, GitHub Actions, Streamlit para as análises que a web não tem.
11. **Substituir:** nada por outra tecnologia. Substituir **comportamentos**: retreino na inferência → artefato congelado; liquidação em GET → monitor/POST; casamento de jogador por nome → crosswalk persistido.
12. **Simplificar:** uma projeção oficial de props (os priors de `prop_model` e `markets` já são idênticos); uma captura e uma liquidação oficiais; a memória de previsões (1 linha por versão, não por variação); `components/ui`; os rótulos de mercado e de lado no front.
13. **Arquitetura recomendada:** Cenário B na versão **"B enxuto"** (`10`, `11`, `12` §0).
14. **Custo operacional:** **zero**. Repositório público (Actions sem cobrança de minutos), execução local, ferramentas da stdlib e uma devDependency MIT opcional. O único custo potencial é a The Odds API, que já é opcional e acionada só por ação explícita.
15. **Esforço estimado:** ~6–8 semanas de trabalho focado de 1 pessoa (estimativa; a revisão considerou a versão inicial de 5–6 semanas subestimada).

## 2. O que a revisão independente mudou

| Item | Antes | Depois |
|---|---|---|
| DATA-01 (arremessos duplicados) | P1, dependente do crosswalk de jogos | **P0**, correção direta pelo mapa canônico que já existe |
| Previsões com ID provisório | 8 | **40 (32 pendentes)**: risco crescendo |
| Modelo legado | "joblib, só hash da pasta" | **JSON do XGBoost + `data_hash`** — já congela o artefato; o motor novo não |
| `shadcn` | órfão | **usado** pelo CSS global; não remover |
| Helper `src/db.py` em 28 arquivos | recomendado | **substituído** por PRAGMA único + correções pontuais (o helper arriscaria quebrar o modo nuvem via `deploy_mode`) |
| Serviço único `player_reading()` | recomendado de saída | **condicionado** a medir a divergência antes |
| openapi-typescript, mover pastas | P2 | **P3** |
| Risco novo | — | **ML-10**: o ML não existe fora da máquina local; unificar exige publicar o artefato (JSON + SHA, nunca pickle vindo de fora) |
| Riscos de migração | — | data de corte nas tabelas imutáveis; cobertura muda ao unificar; liquidação no monitor depende de processo aberto |
| FLOW-10 "0,60 sem calibração" | regra divergente | **exagerado**: é padrão de um controle deslizante ajustável |
| Prioridades conflitantes (backup, lease, aliases, logs) | divergentes entre relatórios | **harmonizadas** em `12` §0 |
| Esforço | 4–6 / 5–6 semanas | **6–8 semanas** |

Não verificados pela revisão: OPS-01 e OPS-03 (exigem rede), contagem de linhas por superfície.

## 3. Maturidade por área

Escala 1 (inicial) a 5 (otimizada), baseada só nas evidências dos relatórios.

| Área | Nota | Motivo principal |
|---|---|---|
| Arquitetura geral / modularidade | 3 | monólito sem abstração prematura, mas núcleo plano de ~100 módulos e fontes de verdade duplicadas |
| Backend / API | 3 | rotas majoritariamente finas; GET com escrita, lock global, sem contratos |
| Frontend | 3,5 | cliente de API centralizado, sem lógica estatística, tsc/eslint limpos; contrato manual, código morto |
| Dados / ingestão | 3 | fallbacks, cooldowns e validação boas; identidade fragmentada e arremessos duplicados |
| Banco / persistência | 3 | escolha certa e volume folgado; sem WAL, sem backup, migração ad hoc |
| Machine Learning | 3,5 | validação e promoção exemplares; produção não reproduzível, calibração não medida nas linhas reais |
| Betting intelligence (estrutura) | 3,5 | odds/EV/grading centralizados e testáveis; múltiplas superfícies com números diferentes |
| Infraestrutura / DevOps | 2 | sem backup, sem log em arquivo, tarefa local não instalada, instalação nova quebra a API, `main` sem proteção |
| Segurança | 3 | serviços locais, CORS e bloqueio de escrita de outra origem; token pessoal como fallback e CI com escrita ampla |
| Testes | 3 | domínio testável, suíte grande (não executada nesta auditoria); faltam testes de paridade e de efeitos colaterais |
| Observabilidade | 1,5 | só console; health caro |
| **Geral** | **3** | **base sólida com problemas de governança, não de tecnologia** |

## 4. Prioridades finais

**P0:** DATA-01 (arremessos em dobro já afetam números exibidos).
**P1:** backup dos dados insubstituíveis; identidade de jogador e liquidação com aliases; uma previsão oficial (após medir a divergência); GETs sem escrita e `/api/health` leve; congelar o artefato de ML; log em arquivo; instalação da API; tarefa diária local; lease com renovação.
**P2:** WAL e timeouts; lock e poda de `odds_board`; calibração nas linhas reais; proteção da `main` e token fine-grained; lockfile; `response_model`.
**P3:** openapi-typescript; mover pastas; código morto do front; rótulos; acessibilidade; índices; `user_version`.

## 5. Limitações desta auditoria

- Nenhum teste, benchmark ou carga concorrente foi executado; tempos citados são de consultas pontuais. Esforços são estimativas.
- A divergência numérica entre superfícies **não foi medida** (exige executar o código sobre uma cópia de `data/`).
- Licenças e atividade dos projetos open source verificadas em 2026-12-12 nas fontes oficiais; os free tiers de hospedagem não foram confirmados online.
- Termos de uso: a NBA proíbe o uso das estatísticas "in connection with any gambling activity". Para uso pessoal é zona cinzenta; o projeto não deve ser distribuído nem comercializado. Termos da ESPN não verificados.
- **Arquitetura boa não significa rentabilidade.** Nada nesta auditoria avalia se o projeto gera vantagem contra as casas; a melhora medida do ML (1,3–3,6% de MAE) é contra o método interno, não contra o mercado.

## 6. Veredito

**Manter a arquitetura e o stack; não reescrever.** O projeto não sofre de tecnologia errada nem de excesso de sofisticação: sofre de **caminhos paralelos que produzem verdades diferentes** e de **operação sem rede de segurança**. O Cenário B enxuto resolve as duas coisas com custo zero, em etapas reversíveis, começando por proteger os dados (backup) e corrigir o único problema que já distorce números exibidos (DATA-01).
