# Como trabalhar neste repositório

O plugin **Ponytail** (nível `full`, ativado pelos próprios hooks a cada sessão) é o fluxo padrão. Este arquivo
só liga as regras do projeto às skills dele; não há sistema paralelo.

## 1. Desenvolvimento (skill `ponytail`)
- Antes de escrever código, procure no repo um helper, componente ou padrão que já resolva (`src/`, `api/`,
  `web/src/lib`, `web/src/components`). Reutilize do jeito que o código ao redor usa.
- Prefira biblioteca padrão e dependências já instaladas. Não adicione dependência, abstração ou arquivo novo
  sem necessidade, nem funcionalidade que não foi pedida.
- Preserve a arquitetura: regras estatísticas em `src/` (e `src/betting`, `src/ml`), rotas finas em `api/`,
  interface em `web/` (Next.js) e no Streamlit (`pages/`, `src/ui/`).

## 2. Testes após cada alteração
| O quê | Comando | Tempo medido (2026-12-03, esta máquina) |
|---|---|---|
| Lint | `.venv/Scripts/python -m ruff check .` | não medido isoladamente |
| Tipos | `.venv/Scripts/python -m mypy src api pages app.py desktop_launcher.py scripts` | não medido isoladamente |
| Testes relevantes | `.venv/Scripts/python -m pytest -q tests/<arquivo>.py` | board/API/ML: 72 testes em ~90 s |
| Suíte completa | `.venv/Scripts/python -m pytest -q` | 668 testes em 5 min 08 s (2026-12-04, máquina livre; 11 min com o treino do motor rodando junto) |
| Web | em `web/`: `npx tsc --noEmit` e `npx eslint src` | não medido isoladamente |

- Rode os testes dos arquivos afetados; a suíte completa antes de commitar mudanças grandes ou compartilhadas.
- Regressão causada pela sua alteração: corrija antes de seguir. Informe sempre aprovados e reprovados.
- Formatação: `ruff format` só nos arquivos que você alterou, nunca em pastas inteiras.
- Tempo de teste: compare com a tabela acima e atualize-a só com números medidos. Nunca invente benchmark.
- Testes nunca leem segredos reais (`.streamlit/secrets.toml`) nem chamam APIs pagas: isole com monkeypatch.

## 3. Revisão e auditoria
- Ao fim de cada tarefa significativa, revise o próprio diff com a skill `ponytail-review`
  (código desnecessário, duplicação, desempenho, segurança) e aplique as correções do que for seu.
- Auditoria completa com `ponytail-audit` quando pedida ou após mudança de arquitetura.
- Atalhos com limite conhecido levam comentário `shortcut: <limite>, <quando melhorar>`;
  `ponytail-debt` lista essa dívida.

## 4. Relatório ao terminar uma tarefa significativa
O que foi feito · arquivos alterados · testes rodados e resultado · problemas encontrados ·
desempenho (só números medidos) · dívida técnica · próximos passos.

## 5. Autonomia
- Operações normais de desenvolvimento (ler, editar, testar, commitar) seguem sem pedir autorização.
- Peça autorização antes de: apagar dados ou arquivos de forma irreversível, `reset --hard`/force push,
  mudar CI/infra, gastar créditos de APIs pagas (The Odds API) ou mexer em `data/*.db`/`*.sqlite` reais.
- Nada está pronto sem verificação: testes, lint e tipos passando, ou o motivo de não terem rodado.

## Regras do projeto
- Toda alteração vira commit e vai para a `main` no GitHub. Antes do push: `git fetch` e confirmar
  `git rev-list --count HEAD..origin/main` = 0.
- Nunca exibir nem copiar a chave da Odds API. Nunca inventar odds, linhas ou resultados históricos.
