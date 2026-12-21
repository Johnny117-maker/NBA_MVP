# Palpites diários sem abrir o aplicativo

A versão 1.3.0 inclui a rotina **Salvar palpites diarios**, executada por GitHub
Actions a cada duas horas, no minuto 17 (UTC). A geração ocorre no GitHub, mesmo
com o PC desligado. Não depende de deixar o Streamlit aberto nem de servidor
próprio. O workflow também aceita execução manual pela aba Actions.

## O que é preservado

Cada jogo elegível recebe a primeira captura pré-jogo, com PTS, REB, AST, faixas
e referências Over/Under de todos os atletas elegíveis, não apenas três por time.
A seleção exige histórico anterior, pelo menos três partidas, média recente de
dez minutos, participação no histórico da temporada e recência de até 45 dias.
Lesionados, suspensos e dúvidas informadas pelo boletim ficam de fora. Sem boletim
válido, não se geram novos palpites individuais. Quando houver histórico de times
suficiente, a captura também inclui favorito, probabilidades e placar previsto.

O modelo usa apenas jogos anteriores ao dia NBA (ET). A captura é conferida
novamente depois do cálculo para impedir gravação após o início. Uma rodada
perdida não é reconstruída posteriormente como se fosse uma previsão original.

## Captura final (perto do início)

Além da captura inicial (até 6 h antes), o workflow roda a cada 15 min das 16:00 às
03:59 UTC e grava uma **captura final** quando faltam até 40 min para o jogo
(`FINAL_CAPTURE_MINUTES` em `src/daily_automation.py`). Ela usa o boletim de lesões
mais recente, então quem foi vetado na última hora sai da lista.

- A captura inicial continua congelada; a final é outra fotografia, com
  `game_key` terminado em `:final`, `phase: "final"` e arquivo `VISITANTE_at_MANDANTE_final.json`.
- `read_snapshots` devolve só as capturas iniciais por padrão. Interface, aprendizado
  por feedback e métricas seguem usando a inicial; a final é apurada e publicada.
- Se o GitHub atrasar a execução e a janela passar, vale a captura inicial.
- Titulares confirmados não entram: a NBA bloqueia os servidores do GitHub (HTTP 403)
  e a ESPN só publica a escalação depois do início.
- Redistribuir os minutos dos vetados entre os companheiros foi testado e não melhorou
  o erro de PTS (4,903 → 4,900, mesmo sabendo quem ficou fora), por isso não foi adotado.
- Sem captura nova, o manifesto do dia só é republicado a cada ~2 h, evitando commits
  vazios na branch do arquivo.

## Armazenamento e auditoria

O repositório permanece **privado**. A branch `codex/daily-archive` armazena:

- `archive/index.json`: índice das datas disponíveis;
- `archive/days/AAAA-MM-DD/manifest.json`: cobertura, pendências e execução;
- `archive/days/AAAA-MM-DD/VISITANTE_at_MANDANTE.json`: captura com SHA-256.

As primeiras capturas não são substituídas por execuções posteriores. Cada
publicação atualiza a referência Git atomicamente e mantém a cadeia de commits.
O relatório distingue jogos salvos, faltantes e janelas pré-jogo já perdidas.
Relatórios HTML também ficam como artifacts da execução por 30 dias; os JSONs
duráveis ficam na branch, sem depender da retenção de artifacts.

A base `prediction-seed-v1` contém só estatísticas públicas e é conferida por
SHA-256. Não inclui previsões locais, chaves, relatórios pessoais ou modelos de
usuários. A rotina usa o GITHUB_TOKEN temporário do próprio workflow. O cache
diário reduz downloads e treinos repetidos; o cache não é o arquivo durável.

## Consultar no sistema

Em **Histórico diário**, selecione a data e abra **Arquivo automático do GitHub**.
A sincronização acontece a cada 15 minutos com o sistema aberto; o botão permite
buscar imediatamente a data escolhida. O importador verifica hashes e datas.

As capturas automáticas e as gravações locais são armazenadas separadamente.
A visualização padrão prefere o registro GitHub mais completo para cada jogo,
sem apagar o original local. A seleção de origem permite consultar só os locais
ou todas as capturas. IDs locais negativos são reconciliados por nome completo
e equipe ao resolver resultados importados; não são tratados como IDs NBA.

Por ser privado, o histórico exige acesso ao repositório. O app aproveita uma
autenticação local do GitHub CLI já existente, quando disponível. Em outro PC,
pode usar `NBA_GITHUB_ARCHIVE_TOKEN` ou `[archive].github_token` no arquivo
protegido `.streamlit/secrets.toml`, com Contents somente leitura. Não envie o
token ao chat nem o inclua em commits. Também é possível baixar os JSONs pelo
navegador autenticado e importá-los, sem instalar GitHub CLI.

## Repositório configurável

Por padrão o app lê o arquivo diário de `Johnny117-maker/NBA_MVP`. Para um fork ou um
repositório renomeado, informe `dono/nome` em `NBA_ARCHIVE_REPOSITORY` (variável de
ambiente, tem prioridade) ou em `[archive].repository` no `.streamlit/secrets.toml`
(há um exemplo em `.streamlit/secrets.example.toml`). Valores fora do formato
`dono/nome` são ignorados e o app volta ao padrão. A verificação de atualizações do
executável continua presa ao repositório oficial, de propósito, porque ela baixa um
programa.

## Limites operacionais

GitHub Actions e as fontes externas podem atrasar ou falhar. O agendamento não é
uma garantia de execução no segundo exato. Confira a execução e a cobertura na
aba Actions; falhas e falta de dados ficam registradas, sem previsões inventadas.
As quotas de Actions da conta continuam aplicáveis. Consultas NBA/ESPN e fontes
alternativas continuam habilitadas.

## Quando a gravação falha

Se o passo de geração falhar, o workflow abre uma issue com o rótulo `falha-palpites-diarios`
com o link da execução. Novas falhas em sequência entram como comentários nessa mesma issue,
e a primeira execução bem-sucedida a fecha sozinha. Para investigar:

1. Abra a execução pelo link da issue e leia o passo **Gerar e preservar antes das partidas**; o
   relatório (artefato `palpites-<dia>-<id>`) mostra cobertura, `waiting`, `incomplete` e erros de fonte.
2. Fonte fora do ar (NBA/ESPN): normalmente passa sozinha na próxima execução (a cada 2 horas).
   Nenhuma previsão é criada depois do início do jogo, então uma janela perdida fica registrada como perdida.
3. Cron parado: o GitHub desativa agendamentos de repositórios sem atividade por 60 dias. Reative em
   **Actions → Salvar palpites diarios → Enable workflow**, ou rode **Run workflow** manualmente.
4. Cota de Actions esgotada (mensagem de limite na aba Actions ou e-mail do GitHub): as execuções param até a
   cota renovar ou o plano mudar. Enquanto isso, execute no computador `python scripts/generate_daily_archive.py`
   com o token configurado, ou abra o aplicativo, que também preserva as previsões antes de cada partida.
5. Falha por permissão (`403`): confirme que o repositório mantém `Settings → Actions → Workflow permissions`
   com leitura e escrita.

Referência: [execuções agendadas do GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
