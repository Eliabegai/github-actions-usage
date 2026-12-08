# Implementation Plan — Execuções de workflows

> **Para agentes:** implemente em ordem, mantendo cada tarefa verde. Faça commits locais por tarefa e não faça push.

**Objetivo:** Publicar no dashboard estático uma visão por execução de todos os workflows dos repositórios monitorados, sem alterar o contrato de billing existente.

**Arquitetura:** Um script Python novo consulta a API REST de Actions com o PAT dedicado, normaliza e valida um contrato separado (`data/workflow-runs.json`) e troca o arquivo somente depois de concluir toda a coleta. O workflow publica esse JSON somente após aprovação explícita de visibilidade; o browser lê o arquivo publicado em paralelo ao billing e aplica filtros e paginação inteiramente locais.

**Tecnologias:** Python 3 e biblioteca padrão (`urllib`, `concurrent.futures`, `unittest`); GitHub Actions; HTML/CSS/JavaScript sem framework.

---

- [ ] 1. Cobrir e implementar a sincronização atômica de runs e jobs da API GitHub.
      Criar testes `unittest` determinísticos, com transporte HTTP e relógio injetáveis/mocados, antes de implementar `scripts/sync-workflow-runs.py`. O módulo deve validar `ORG_SLUG`, `MONITORED_REPOSITORIES` (remover espaços e duplicados; lista vazia falha sem HTTP) e `ACTIONS_READ_PAT`; capturar uma única hora UTC; usar os headers GitHub obrigatórios sem expor token, corpo, título ou URL sensível em logs; e gravar em arquivo temporário no diretório de saída, validar o JSON completo e então substituir `data/workflow-runs.json` com `Path.replace`.

      Implementar o cliente para ler exatamente as páginas 1 e 2 de `GET /repos/{owner}/{repo}/actions/runs?per_page=100&page=N`, sem filtros de branch/evento/status/PR; manter no máximo 200 runs cujo `run_started_at` ou, quando ausente, `created_at` esteja nos 30 dias desde `fetchedAt`; e processar repositórios sequencialmente. Para cada run selecionada, paginar `jobs?filter=all&per_page=100&page=N` até página vazia ou com menos de 100 jobs e usar `ThreadPoolExecutor(max_workers=4)` para buscar no máximo quatro runs concorrentes por repositório. Falhas de páginas, schema ou contrato devem abortar toda a execução e preservar qualquer arquivo anterior.

      Implementar uma única nova tentativa para rede, `408` e `5xx` após dois segundos, e para `403`/`429` depois de `Retry-After` ou `X-RateLimit-Reset` quando presentes. Não repetir `400`, `401`, `404` nem schema inválido. O normalizador deve preservar tentativas de runs/jobs, aplicar as regras de fallback de `workflowName` e `displayTitle`, categorizar na precedência Development → Produção → PR/typecheck → Cron → Manual → Outro, calcular duração ativa em parede e arredondar minutos individualmente por job antes de somar. Deve distinguir `complete`, `partial` e `unavailable`, publicar `null` quando a spec não permite aproximação e validar todos os tipos, datas UTC, inteiros e campos obrigatórios do schema v1 antes da troca.

      Os testes devem cobrir os dez cenários de aceitação da spec no que é responsabilidade da sincronização: eventos/categorias sem filtro; 0/1/59/60/61 segundos; jobs paralelos; reexecuções e `filter=all`; job em andamento e em fila; datas ausentes; duas páginas de runs, retenção e mais de 100 jobs; retry/falha para `401`, `403`, `404`, `408`, `429`, `5xx`, timeout e schema inválido; arquivo anterior intacto após erro; e o contrato serializado.
      Files: criar `scripts/sync-workflow-runs.py`; criar `tests/test_sync_workflow_runs.py`; criar os fixtures JSON em `tests/fixtures/workflow-runs/` somente quando reduzirem duplicação entre os casos.
      Verify: `python3 -m unittest discover -s tests -v` — todos os cenários de sincronização passam sem acessar a rede; `python3 -m py_compile scripts/sync-workflow-runs.py` — compila sem erro.

- [ ] 2. Integrar a sincronização e a publicação opt-in no único workflow Pages sem modificar o billing.
      Atualizar `.github/workflows/update-and-deploy.yml` para fornecer `ORG_SLUG`, `MONITORED_REPOSITORIES` e `ACTIONS_READ_PAT` somente ao processo Python, executando `python3 scripts/sync-workflow-runs.py --out data/workflow-runs.json` antes de montar o artifact. Como a spec exige aprovação explícita antes de tornar campos dos runs públicos, usar a variável de Actions `PUBLISH_WORKFLOW_RUNS` com valor exato `true` como a aprovação auditável: quando ela não for `true`, pular a sincronização e não copiar o JSON; quando for `true`, configurações ausentes ou qualquer falha da sincronização encerra o job antes de `Upload artifact`.

      No passo de montagem, copiar `data/workflow-runs.json` para `site/data/workflow-runs.json` somente após sincronização bem-sucedida e aprovação; conservar sem alteração a coleta, o contrato e a cópia de `data/usage.json`. Atualizar o README com as três credenciais de leitura, o formato CSV, permissões de PAT classic/fine-grained, o risco de visibilidade pública e o opt-in `PUBLISH_WORKFLOW_RUNS=true`, além de esclarecer que billing consolidado continua oficial e minutos de jobs são estimativas.
      Files: modificar `.github/workflows/update-and-deploy.yml`; modificar `README.md`.
      Verify: `ruby -e 'require "yaml"; YAML.load_file(".github/workflows/update-and-deploy.yml"); puts "workflow YAML valid"'` — o YAML do workflow é válido com o parser disponível no ambiente; `python3 -m py_compile scripts/build-usage.py scripts/sync-workflow-runs.py`; `git diff --check` — todos sem erro. Na revisão do PR, confirmar que `ACTIONS_READ_PAT` não é interpolado em argumentos, logs, JSON ou artifact e que `Upload artifact` só é alcançável após a sync aprovada.

- [ ] 3. Adicionar a estrutura acessível e o estilo responsivo da seção de execuções.
      Inserir depois dos painéis de billing uma seção `Execuções de workflows` com metadados de última sincronização, quatro `<select>` para repositório/branch/gatilho/status, tabela semântica com as oito colunas exigidas, corpo para estado vazio ou indisponível e controles de paginação locais. Estender o CSS existente para os filtros, badges de categoria, status, tabela rolável em viewport estreito e paginação, preservando os estilos e painéis de billing atuais.
      Files: modificar `index.html`; modificar `styles.css`.
      Verify: `node --check app.js` — o JavaScript existente continua sintaticamente válido; iniciar `python3 -m http.server 8080` na raiz e, no navegador, confirmar que os cards e painéis de billing ainda renderizam antes de o JSON de runs estar disponível e que a seção reserva um estado de indisponibilidade legível.

- [ ] 4. Carregar, validar e renderizar runs no browser sem qualquer chamada à API GitHub.
      Estender `app.js` para iniciar os fetches cache-busted de `data/usage.json` e `data/workflow-runs.json` em paralelo. Usar resultados independentes, para que falha, JSON inválido ou schema incompatível de runs renderize somente a seção como indisponível sem ocultar billing; validar `schemaVersion: 1`, metadados, listas e campos usados pela UI antes de renderizar dados publicados.

      Manter em memória todas as runs válidas, ordenar por `startedAt` decrescente e, sem início, `createdAt` decrescente; preencher opções dos filtros a partir do dataset; filtrar apenas localmente; retornar à primeira página quando algum filtro mudar; e paginar 50 linhas. Cada linha deve criar DOM seguro para repositório, workflow, título/commit, branch, gatilho original, combinação `status`/`conclusion`, duração ativa e minutos faturáveis. Mostrar valores desconhecidos de status sem classificá-los como êxito ou falha, `null` como `Indisponível`, o sufixo `estimado` para `jobsStatus: partial`, badge opcional de categoria e um link para `htmlUrl` com nova aba e `rel="noopener noreferrer"`. O estado vazio deve distinguir nenhuma run no arquivo de nenhuma run após filtros.
      Files: modificar `app.js`.
      Verify: `node --check app.js` — sem erro de sintaxe; com um `data/workflow-runs.json` de fixture servido localmente, confirmar manualmente que development, main, PR/typecheck, cron, manual e outros aparecem, os quatro filtros e paginação não fazem novas requisições, links abrem com proteção e durações/minutos seguem os rótulos previstos.

- [ ] 5. Executar a regressão integrada, revisar a implementação contra a spec e preparar os commits locais.
      Rodar a suíte de sincronização, validação de sintaxe Python e JavaScript, inspeção de whitespace e a verificação manual do dashboard estático. Revisar cada requisito da spec contra o diff final: escopo sem filtros remotos, retenção/paginação, concorrência limitada, retries, atomicidade e segredo; contrato e cálculo por job/tentativas; gate de publicação; interface/filtros/paginação/estados; e regressão de billing. Não introduzir alterações em `.agents/`, não fazer push e confirmar que a árvore parte de `main` em `a94e61e6e069e008f33cebe370b2310f946eee55`.
      Files: revisar `scripts/sync-workflow-runs.py`, `tests/test_sync_workflow_runs.py`, `tests/fixtures/workflow-runs/`, `.github/workflows/update-and-deploy.yml`, `README.md`, `index.html`, `styles.css` e `app.js`.
      Verify: `python3 -m unittest discover -s tests -v && python3 -m py_compile scripts/build-usage.py scripts/fetch-billing-sample.py scripts/sync-workflow-runs.py && node --check app.js && git diff --check` — todos passam; `git -C /Users/eliabenextil/Projects_Nextil/github-actions-usage/.worktrees/execucoes-workflows diff main...HEAD` — mostra apenas plano e implementação desta feature; navegação manual local confirma billing e os três estados da seção de runs (dados, vazio por filtros/retensão e indisponível).

## Revisão sistemática contra a spec

| Requisito da spec | Cobertura no plano |
| --- | --- |
| Todos os runs/eventos, categoria com precedência e ordenação | Tarefas 1 e 4 |
| Retenção de 30 dias, 2 páginas/200 runs e jobs sem teto | Tarefa 1 |
| Tentativas, concorrência por repositório, retry/rate limit e logs seguros | Tarefa 1 |
| Contrato v1, datas, fallback, duração de parede e minutos por job | Tarefa 1 |
| Falhas atômicas e preservação do artifact anterior | Tarefas 1 e 2 |
| Credenciais dedicadas, não uso de `GITHUB_TOKEN` e aprovação de visibilidade | Tarefa 2 |
| `usage.json` e fluxo de billing sem regressão | Tarefas 2 e 5 |
| Fetch paralelo, filtros locais, tabela, badges, links e paginação de 50 | Tarefas 3 e 4 |
| Estados vazio/indisponível, status desconhecido e valores `null` | Tarefa 4 |
| Dez testes de aceitação e regressão final | Tarefas 1, 4 e 5 |

A revisão encontrou uma decisão de integração que o design exige mas não nomeia: a aprovação explícita de tornar dados públicos é representada por `PUBLISH_WORKFLOW_RUNS=true`. O valor ausente ou diferente de `true` não publica o arquivo, mantendo o dashboard de billing em funcionamento. Nenhuma outra regra de comportamento foi adicionada além desse gate necessário para cumprir a condição de visibilidade.

## Digest

- `.github/workflows/update-and-deploy.yml:1-119` (`build` e `Assemble site`): acrescentar o gate `PUBLISH_WORKFLOW_RUNS`, a sync com variáveis/secret de leitura e a cópia condicional de `workflow-runs.json`. Coberto por `tests/test_sync_workflow_runs.py` para o produtor e por inspeção do fluxo de artifact; baseline validado com `git diff --check`.
- `scripts/sync-workflow-runs.py` (novo, `main`, cliente HTTP, normalização, validação e escrita atômica): produzir o contrato v1 e falhar antes de alterar a saída. Coberto por `tests/test_sync_workflow_runs.py`; baseline executou `python3 -m py_compile scripts/build-usage.py scripts/fetch-billing-sample.py` com sucesso.
- `tests/test_sync_workflow_runs.py` e `tests/fixtures/workflow-runs/` (novos): mockar páginas, relógio, erros HTTP/rede e arquivos para os cenários de aceitação. Verificado após implementação por `python3 -m unittest discover -s tests -v`; não havia suíte de testes no baseline.
- `README.md:1-113` (setup, sincronização, estrutura e leitura do dashboard): documentar configuração, aprovação de publicação e diferença entre billing e estimativa por jobs. Conferido pelo diff e revisão contra a spec.
- `index.html:57-194` (painéis e rodapé): acrescentar markup da seção, filtros, tabela, estados e paginação depois dos indicadores existentes. Verificado localmente com `python3 -m http.server 8080`.
- `styles.css:218-565` (painéis, listas, responsividade e rodapé): estilizar controles, tabela, badges, estados e overflow móvel sem alterar os painéis existentes. Verificado na renderização local.
- `app.js:5-556` (`els`, formatação, renderização e `loadUsage`): carregar os dois contratos em paralelo, validar/renderizar runs e manter billing independente de erro na nova fonte. Baseline validado com `node --check app.js`; após implementação, rodar o mesmo comando e a navegação manual indicada na tarefa 5.

## Evidência de validação interativa

Em 2026-12-08, Firefox 161 em modo headless foi controlado pela interface WebDriver BiDi contra uma fixture temporária servida localmente. A fixture válida continha 51 runs distribuídas entre `development`, `main`, `pull_request`, `pull_request_target`, `schedule`, `workflow_dispatch` e `workflow_call`.

- A tabela renderizou as oito colunas exigidas e 50 linhas na página 1, seguida de uma linha na página 2.
- Os filtros derivaram as branches e gatilhos da fixture, reiniciaram a paginação e não fizeram nova requisição para `workflow-runs.json`.
- A combinação local de filtros exibiu o estado vazio, e links de runs tinham `target="_blank"`, `rel="noopener noreferrer"` e URL `https://github.com/`.
- Uma fixture válida sem runs exibiu o estado vazio de retenção. Uma fixture com contrato inválido exibiu indisponibilidade, desabilitou filtros/paginação e manteve o carregamento de billing independente.

Os arquivos de fixture, perfil do Firefox e servidor HTTP usados nessa validação ficaram em diretórios temporários fora do repositório e foram removidos após a verificação.
