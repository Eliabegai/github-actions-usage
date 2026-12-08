# Design: execuções de workflows no dashboard

**Data:** 2026-12-08

**Status:** aprovado para implementação

## Objetivo

Ampliar o dashboard estático para permitir investigar o consumo de GitHub Actions por execução dos repositórios monitorados. O painel continuará mostrando o resumo oficial de billing da organização e acrescentará uma lista de runs de todos os workflows, sem filtrar por branch, nome de workflow ou evento.

Cada run exibirá repositório, nome do workflow, título ou commit, branch, gatilho, status, duração ativa e minutos faturáveis estimados. A lista precisa cobrir, quando existirem no período retido, runs de `development`, `main`/produção, pull request/typecheck, cron, disparo manual e qualquer outro evento.

Os minutos por run não substituem o total de billing. O resumo de billing continua sendo a fonte oficial consolidada da organização. O painel identificará o novo valor como **Minutos faturáveis estimados (jobs)**, porque ele soma a duração de jobs e não aplica multiplicadores de sistema operacional, descontos, créditos ou atrasos de consolidação da fatura.

## Escopo e regras de apresentação

- Consultar todos os runs dos repositórios configurados, dentro da retenção definida neste documento. Não aplicar parâmetros `branch`, `event`, `status` ou `exclude_pull_requests` à consulta de runs.
- Ordenar a tabela por `startedAt` decrescente; runs sem início ficam depois das runs com início conhecido e são ordenados por `createdAt` decrescente.
- Manter runs concluídas, em fila e em execução. Runs com conclusão `failure`, `cancelled`, `skipped`, `timed_out`, `neutral`, `action_required` ou qualquer valor novo retornado pela API também aparecem.
- Oferecer filtros locais por repositório, branch, gatilho e status. Eles nunca acionam uma consulta à API nem removem dados do arquivo publicado.
- Usar uma categoria visual somente como ajuda de leitura. O gatilho conserva o valor original da API e é o valor usado pelo filtro.

| Categoria | Regra, nesta ordem | Exemplos |
| --- | --- | --- |
| Development | `headBranch` é `development` | CI e deploy de desenvolvimento |
| Produção | `headBranch` é `main` | CI e deploy de produção |
| PR/typecheck | `event` é `pull_request` ou `pull_request_target` | checks de pull request |
| Cron | `event` é `schedule` | tarefas agendadas |
| Manual | `event` é `workflow_dispatch` | execução iniciada na aba Actions |
| Outro | nenhuma regra anterior se aplica | `push`, `workflow_call`, `repository_dispatch` |

A precedência por branch permite identificar como development ou produção um run acionado por `push`. Um pull request cuja branch de origem se chame `development` continua na categoria Development pela mesma regra. O gatilho `pull_request` ainda fica visível no campo próprio.

## Arquitetura

O workflow existente `.github/workflows/update-and-deploy.yml` continuará sendo a única sincronização agendada e manual do dashboard. Antes da montagem do artifact Pages, ele executará um script Python que lê runs e jobs, normaliza os dados e grava `data/workflow-runs.json`. A etapa de montagem copiará o arquivo para `site/data/workflow-runs.json`, ao lado de `site/data/usage.json`.

```text
workflow do dashboard (cron, manual ou push do dashboard)
  -> GitHub REST API: runs por repositório monitorado
  -> GitHub REST API: jobs de cada run, incluindo tentativas anteriores
  -> script local de sincronização e validação
  -> data/workflow-runs.json
  -> artifact GitHub Pages
  -> dashboard estático: fetch do JSON, filtros e paginação locais
```

O browser não chama a API GitHub e não recebe tokens. `usage.json` mantém seu contrato atual e continua sendo produzido pelo script de billing existente. `workflow-runs.json` é um contrato separado, com retenção própria, para que a evolução do painel de execuções não altere os cards atuais.

### Configuração e acesso

| Item | Origem | Uso |
| --- | --- | --- |
| `ORG_SLUG` | variável de Actions já existente | owner das URLs REST e valor publicado como organização |
| `MONITORED_REPOSITORIES` | nova variável de Actions | CSV obrigatório de nomes relativos à organização, por exemplo `nextil-web-frontend,nextil-web-backend,github-actions-usage` |
| `ACTIONS_READ_PAT` | novo secret de Actions | token somente leitura para listar runs e jobs dos repositórios monitorados |

O script remove espaços e duplicados de `MONITORED_REPOSITORIES`; uma lista vazia encerra a sincronização antes de qualquer chamada HTTP. Para repositórios privados, um token classic precisa do escopo `repo`; um fine-grained token precisa de acesso aos repositórios monitorados e permissão **Actions: Read**. O `GITHUB_TOKEN` do repositório do dashboard não é usado para consultar os outros repositórios.

O token só é passado por variável de ambiente ao processo de sincronização. Ele não pode constar em argumentos de linha de comando, JSON, logs, artifact ou mensagens de erro.

O Pages atual é público. `workflow-runs.json` tornará públicos nomes de repositórios, branches, títulos/commits, status e URLs dos runs. A ativação desta área depende da aprovação explícita do owner da organização para essa visibilidade; sem essa aprovação, o workflow não deve copiar nem publicar o arquivo de runs.

## API e fluxo de sincronização

As chamadas usam `Accept: application/vnd.github+json` e `X-GitHub-Api-Version: 2022-11-28`.

1. O workflow inicia por cron de seis horas, `workflow_dispatch` ou push nos arquivos já observados pelo workflow existente.
2. O script obtém a hora UTC uma vez, em `fetchedAt`, e valida `ORG_SLUG`, `MONITORED_REPOSITORIES` e `ACTIONS_READ_PAT`.
3. Para cada repositório, em sequência, o script chama `GET /repos/{owner}/{repo}/actions/runs?per_page=100&page={n}` para as páginas 1 e 2. Não envia filtros de evento, branch, status ou pull request.
4. O script seleciona no máximo 200 runs por repositório cujo `run_started_at`, quando presente, seja igual ou posterior a `fetchedAt - 30 dias`. Runs sem `run_started_at` são mantidas se `created_at` estiver no mesmo período, pois podem estar em fila. As runs mais antigas são descartadas depois da leitura; a limitação de duas páginas é determinística e não depende da ordenação implícita da API.
5. Para cada run selecionada, o script chama `GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs?filter=all&per_page=100&page={n}` até não haver mais jobs. `filter=all` inclui jobs de tentativas anteriores de uma run que foi reexecutada, evitando omitir minutos que foram efetivamente executados.
6. As consultas de jobs usam até quatro requisições concorrentes dentro do mesmo repositório. O próximo repositório só começa depois que todos os jobs do anterior terminarem. Isso limita os picos sem reduzir a cobertura.
7. O script transforma os dados, valida o contrato, ordena todas as runs globalmente e grava um arquivo temporário no mesmo diretório. Depois de gravar e validar o JSON completo, renomeia o arquivo temporário para `data/workflow-runs.json`.
8. A montagem do site só copia esse arquivo e publica o artifact quando a sincronização termina com sucesso. Em falha, o job encerra antes de `Upload artifact`; o Pages continua exibindo o último artifact publicado com êxito.

Referências oficiais da API:

- [List workflow runs for a repository](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-repository)
- [List jobs for a workflow run](https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run)

## Contrato de `data/workflow-runs.json`

Datas usam ISO 8601 em UTC. Campos terminados em `Seconds` são inteiros. Campos terminados em `Minutes` são inteiros. Valores que não podem ser calculados são `null`, nunca `0` por aproximação.

```json
{
  "schemaVersion": 1,
  "fetchedAt": "2026-12-08T12:00:00Z",
  "organization": "appnextil",
  "retention": {
    "maxRunsPerRepository": 200,
    "startedAfter": "2026-11-08T12:00:00Z"
  },
  "repositories": [
    "nextil-web-frontend",
    "nextil-web-backend"
  ],
  "runs": [
    {
      "id": 123456789,
      "repository": "nextil-web-frontend",
      "workflowId": 987654,
      "workflowName": "CI",
      "runNumber": 412,
      "runAttempt": 2,
      "displayTitle": "feat: ajustar checkout",
      "headSha": "0123456789abcdef0123456789abcdef01234567",
      "headBranch": "development",
      "event": "push",
      "category": "development",
      "status": "completed",
      "conclusion": "success",
      "createdAt": "2026-12-08T10:00:00Z",
      "startedAt": "2026-12-08T10:01:00Z",
      "updatedAt": "2026-12-08T10:18:10Z",
      "activeDurationSeconds": 1030,
      "billingMinutes": 17,
      "jobsStatus": "complete",
      "jobs": [
        {
          "id": 24680,
          "runAttempt": 1,
          "name": "test",
          "status": "completed",
          "conclusion": "failure",
          "startedAt": "2026-12-08T10:01:00Z",
          "completedAt": "2026-12-08T10:08:10Z",
          "durationSeconds": 430,
          "billingMinutes": 8
        },
        {
          "id": 24681,
          "runAttempt": 2,
          "name": "test",
          "status": "completed",
          "conclusion": "success",
          "startedAt": "2026-12-08T10:10:00Z",
          "completedAt": "2026-12-08T10:18:10Z",
          "durationSeconds": 490,
          "billingMinutes": 9
        }
      ],
      "htmlUrl": "https://github.com/appnextil/nextil-web-frontend/actions/runs/123456789"
    }
  ]
}
```

### Regras de normalização

- `workflowName` vem de `name`. Quando a API retornar `null` ou vazio, o valor publicado é `"(workflow sem nome)"`.
- `displayTitle` vem de `display_title`. Sem esse valor, usa a primeira linha de `head_commit.message`; depois o SHA curto de 12 caracteres; por último, a concatenação de `"Run #"` com `runNumber`. O JSON preserva o SHA completo em `headSha`.
- `headBranch`, `conclusion`, `startedAt` e `updatedAt` podem ser `null` quando a API não informar o campo.
- `runAttempt` é o valor de `run_attempt` da run. Cada job preserva seu próprio `run_attempt`, pois `filter=all` retorna jobs de mais de uma tentativa.
- `activeDurationSeconds` mede tempo de parede da run, não a soma de jobs paralelos: `max(0, términoDaRun - startedAt)`. Para uma run concluída, `términoDaRun` é `updatedAt`; para uma run ainda em execução, é `fetchedAt`; sem `startedAt` ou com data inválida, o valor é `null`.
- `jobsStatus` é `complete` quando todos os jobs retornados estão concluídos com datas válidas, `partial` quando há job iniciado sem `completedAt` e `unavailable` quando a lista de jobs não pôde ser obtida. Uma run com job concluído sem uma das datas tem `jobsStatus: "unavailable"`.

## Cálculo de minutos faturáveis

Para cada job com `startedAt` e um término válido, calcular:

```text
durationSeconds = max(0, término - startedAt)
billingMinutes = ceil(durationSeconds / 60)
run.billingMinutes = sum(billingMinutes de cada job calculável)
```

O término é `completedAt` para job concluído e `fetchedAt` para job iniciado que ainda está em execução. O arredondamento acontece em cada job antes da soma. Portanto, jobs de 59, 60 e 61 segundos consomem, respectivamente, 1, 1 e 2 minutos; dois jobs paralelos de 61 segundos consomem 4 minutos mesmo que a duração ativa da run seja próxima de 61 segundos.

Um job em fila, sem `startedAt`, não executou minutos e não contribui para a soma. Um job concluído sem `startedAt` ou `completedAt`, uma resposta incompleta de jobs ou erro de paginação torna `run.billingMinutes` igual a `null`; o painel mostra **Indisponível** em vez de um total parcial. Para run com job em andamento e todos os demais campos válidos, o total é uma estimativa na hora de `fetchedAt` e `jobsStatus` é `partial`.

A soma inclui todas as tentativas retornadas por `filter=all`. Uma reexecução que falhou e depois teve sucesso mostra o custo das duas tentativas, porque ambas consumiram runner.

## Paginação, limites e taxa de requisições

- Runs: exatamente até duas páginas de 100 itens por repositório, com teto de 200 runs. O filtro de retenção de 30 dias é aplicado localmente depois da leitura.
- Jobs: páginas de 100 itens até obter uma página vazia ou uma página menor que 100. Não há teto artificial de jobs por run, pois truncá-los alteraria o total de minutos.
- Interface: a tabela pagina localmente em blocos de 50 linhas. Alterar filtro ou página não faz nova consulta HTTP.
- `403` e `429`: se houver `Retry-After`, esperar o número de segundos indicado; caso contrário, se houver `X-RateLimit-Reset`, esperar até esse instante UTC. Fazer uma única nova tentativa após a espera.
- Erros transitórios de rede e `5xx`: fazer uma única nova tentativa após espera exponencial de dois segundos. Para `408`, aplicar a mesma regra.
- Não repetir automaticamente respostas `400`, `401`, `404` ou schema inválido. Elas indicam configuração, acesso ou contrato incorreto.

Os logs registram somente repositório, endpoint sem query sensível, código HTTP, contagem de páginas, runs, jobs e duração da sincronização. Eles não registram token, corpo de resposta, título de commit ou URL assinada.

## Erros e publicação atômica

| Situação | Resultado |
| --- | --- |
| `MONITORED_REPOSITORIES`, `ORG_SLUG` ou `ACTIONS_READ_PAT` ausente | Falhar antes de consultar a API. |
| Repositório configurado retorna `404` | Falhar; a lista configurada define a cobertura exigida. |
| Token retorna `401` ou `403` depois da regra de nova tentativa aplicável | Falhar sem revelar token ou corpo da resposta. |
| `429`, limite secundário ou `403` com cabeçalho de rate limit | Esperar conforme cabeçalho, tentar uma vez e falhar se persistir. |
| Rede, `408` ou `5xx` persistente | Tentar uma vez após dois segundos e falhar se persistir. |
| Uma página de jobs falha ou não respeita o schema | Falhar; nenhum total parcial é publicado. |
| Run sem datas | Publicar a run quando a lista de jobs estiver íntegra, com duração e/ou minutos `null` conforme as regras do contrato. |
| Serialização ou validação local falha | Falhar antes de substituir `workflow-runs.json`. |

A sincronização não publica um arquivo parcialmente atualizado. O arquivo temporário só substitui `data/workflow-runs.json` depois de toda a coleta e validação. Como `Upload artifact` depende do êxito do script, uma falha também não publica um artifact Pages novo. A interface deve tratar erro de rede ou JSON inválido no fetch como indisponibilidade da seção, mantendo os indicadores de billing já renderizados; para dados antigos publicados com êxito, ela mostra `fetchedAt` como data da última sincronização bem-sucedida.

## Interface do dashboard

Adicionar a seção **Execuções de workflows** depois dos indicadores existentes. Carregar `data/workflow-runs.json` em paralelo com `data/usage.json`, com cache-bust no mesmo padrão já usado para billing. A seção terá:

- filtros locais de repositório, branch, gatilho e status;
- tabela com as colunas **Repositório**, **Workflow**, **Título/commit**, **Branch**, **Gatilho**, **Status**, **Duração ativa** e **Minutos faturáveis**;
- badge opcional da categoria; ele não substitui o valor de gatilho;
- link em nova aba para `htmlUrl`, com `rel="noopener noreferrer"`;
- paginação local de 50 linhas;
- estado vazio para nenhuma run dentro da retenção ou dos filtros;
- estado indisponível para falha ao buscar ou validar `workflow-runs.json`.

A coluna de status combina `status` e `conclusion`. A interface mapeia os valores conhecidos para rótulos legíveis, mas conserva e mostra valores desconhecidos sem classificá-los como sucesso ou falha. Duração e minutos `null` são apresentados como **Indisponível**; minutos de run com `jobsStatus: "partial"` recebem o sufixo **estimado**.

## Testes de aceitação para a implementação futura

1. Fixture com runs de `development`, `main`, `pull_request`, `pull_request_target`, `schedule`, `workflow_dispatch`, `push` e `workflow_call`, confirmando que nenhuma run é filtrada e que a categoria segue a precedência documentada.
2. Fixture de jobs com 0, 1, 59, 60 e 61 segundos, verificando arredondamento por job e soma da run.
3. Dois jobs paralelos de 61 segundos, verificando `activeDurationSeconds` de tempo de parede e `billingMinutes` igual a 4.
4. Run com `run_attempt: 2` e jobs de tentativas 1 e 2 retornados por `filter=all`, verificando que as duas tentativas são publicadas e entram na soma.
5. Job iniciado sem `completed_at`, verificando término provisório em `fetchedAt`, `jobsStatus: "partial"` e rótulo estimado. Job em fila sem `started_at` não soma minutos.
6. Job concluído sem data obrigatória, verificando `jobsStatus: "unavailable"` e `billingMinutes: null`; run sem início verifica `activeDurationSeconds: null` sem valores negativos.
7. Duas páginas de runs e mais de 100 jobs em uma run, verificando o teto de 200 runs, o filtro local de 30 dias e a paginação completa de jobs.
8. Respostas `401`, `403`, `404`, `408`, `429`, `5xx`, timeout e schema inválido, verificando uma única tentativa permitida, preservação do arquivo anterior e ausência de publicação de artifact novo.
9. Validação do contrato JSON e da interface: colunas exigidas, filtros, paginação de 50 linhas, estado vazio, estado indisponível e abertura segura do link.
10. Regressão do dashboard de billing: `usage.json`, seus cards e o fluxo existente de billing permanecem inalterados.

## Fora de escopo

- Reconciliação automática do total de jobs com a fatura oficial ou cálculo de multiplicadores de macOS e Windows.
- Histórico anterior a 30 dias ou além das 200 runs mais recentes lidas por repositório em uma sincronização.
- Alterações nos workflows dos repositórios monitorados.
- Alertas, exportação CSV, autenticação do Pages ou exposição de logs de jobs no dashboard.
