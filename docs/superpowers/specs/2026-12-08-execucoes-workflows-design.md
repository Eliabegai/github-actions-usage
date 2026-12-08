# Design: execuções de workflows no dashboard

**Data:** 2026-12-08

**Status:** aprovado para implementação

**Escopo:** ampliar o dashboard estático para exibir todas as execuções dos repositórios monitorados, sem substituir os indicadores de billing já publicados.

## Objetivo

Permitir investigar o consumo de GitHub Actions por execução, inclusive execuções de development, `main`/produção, pull requests/typecheck, cron, disparo manual e qualquer outro workflow. A nova área deve listar cada run com o repositório, workflow, título ou commit, branch, gatilho, status, duração ativa e minutos faturáveis calculados a partir dos jobs.

A fonte de minutos do painel de execuções será independente do resumo de billing: o resumo continua sendo o valor oficial agregado da organização, enquanto os minutos por execução são uma estimativa explicável por job. Diferenças entre ambos são esperadas por multiplicadores de sistema operacional, descontos/créditos, arredondamentos e atraso de consolidação da API de billing.

## Escopo funcional

- Incluir runs de **todos** os workflows dos repositórios configurados como monitorados. Não filtrar por nome de workflow, branch ou evento.
- Exibir uma tabela ordenada por início mais recente, com filtros locais por repositório, branch, gatilho e status.
- Preservar runs concluídos e em andamento retornados pela API. Runs cancelados, com falha, pulados ou expirados também aparecem quando retornados.
- Distinguir visualmente as categorias usuais sem ocultar as demais:

| Categoria apresentada | Regra de identificação | Exemplos |
| --- | --- | --- |
| Development | `head_branch` igual a `development` | deploy/CI de desenvolvimento |
| Produção | `head_branch` igual a `main` | deploy/CI de produção |
| PR/typecheck | evento `pull_request` ou `pull_request_target` | checks de pull request |
| Cron | evento `schedule` | tarefas agendadas |
| Manual | evento `workflow_dispatch` | execução iniciada na aba Actions |
| Outro | qualquer evento não listado | `push`, `workflow_call`, `repository_dispatch` |

A categoria é apenas uma ajuda de leitura. O campo de gatilho mantém o valor original da API e prevalece para filtragem.

## Arquitetura

O workflow existente de atualização do Pages ganha uma etapa de sincronização antes de montar o site. Essa etapa executa um script Python local no runner e publica o resultado junto de `data/usage.json`. O browser continua sem chamar a API GitHub e sem receber tokens.

```text
GitHub Actions agendado/manual
  -> GitHub REST API (repos monitorados -> workflow runs -> jobs)
  -> script de sincronização e normalização
  -> data/workflow-runs.json
  -> artifact Pages
  -> dashboard estático (filtros e renderização locais)
```

A sincronização usa um PAT de leitura separado do `BILLING_PAT`, por exemplo `ACTIONS_READ_PAT`. Ele deve ter acesso somente de leitura aos repositórios privados monitorados e permissão suficiente para ler Actions. O `GITHUB_TOKEN` do repositório do dashboard não é suficiente para consultar os demais repositórios privados. O segredo nunca é escrito em JSON, logs ou artifact.

A lista de repositórios monitorados vem de uma variável de Actions `MONITORED_REPOSITORIES`, em CSV, com nomes relativos à organização, por exemplo `nextil-web-frontend,nextil-web-backend,github-actions-usage`. A lista é obrigatória e é a definição de cobertura do painel. Repositórios sem acesso devem ser reportados como falha por repositório, sem fazer o script inventar dados.

O dashboard carrega `data/workflow-runs.json` além de `data/usage.json`. A separação evita alterar o contrato atual de billing e permite que o arquivo de execuções tenha retenção e paginação próprias.

Referências da API REST:

- [List organization repositories](https://docs.github.com/en/rest/repos/repos#list-organization-repositories) para validação opcional da configuração.
- [List workflow runs for a repository](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-repository).
- [List jobs for a workflow run](https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run).

## Fluxo de sincronização

1. O workflow do dashboard é iniciado pelo cron de seis horas, `workflow_dispatch` ou alteração do próprio dashboard.
2. O script lê `ORG_SLUG` e `MONITORED_REPOSITORIES`, normaliza espaços, remove duplicados e falha antes de consultar a API se a lista ficar vazia.
3. Para cada repositório, consulta `GET /repos/{owner}/{repo}/actions/runs` com `per_page=100`, seguindo a paginação até o limite de retenção definido abaixo.
4. Para cada run retornada, consulta `GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs` com `per_page=100`, seguindo todas as páginas de jobs.
5. O script calcula os campos derivados, ordena por `run_started_at` decrescente e grava um único JSON de forma atômica.
6. O workflow copia o JSON para `site/data/` e publica o artifact Pages somente se a geração terminar com sucesso.

Não há tentativa de inferir jobs ausentes a partir do tempo total da run. Se a consulta de jobs falhar, a run é preservada com `billingMinutes: null`, `jobsStatus: "unavailable"` e a falha fica no bloco `sync.errors`.

## Modelo de dados publicado

`data/workflow-runs.json` terá o seguinte contrato. Datas estão em ISO 8601 UTC. Durações são inteiros em segundos ou minutos conforme o nome do campo.

```json
{
  "fetchedAt": "2026-12-08T12:00:00Z",
  "organization": "appnextil",
  "retention": { "maxRunsPerRepository": 200, "oldestStartedAt": "2026-11-08T00:00:00Z" },
  "sync": {
    "repositories": ["nextil-web-frontend", "nextil-web-backend"],
    "errors": []
  },
  "runs": [
    {
      "id": 123456789,
      "repository": "nextil-web-frontend",
      "workflowId": 987654,
      "workflowName": "CI",
      "runNumber": 412,
      "displayTitle": "feat: ajustar checkout",
      "headSha": "0123456789abcdef0123456789abcdef01234567",
      "headBranch": "development",
      "event": "push",
      "category": "development",
      "status": "completed",
      "conclusion": "success",
      "createdAt": "2026-12-08T10:00:00Z",
      "startedAt": "2026-12-08T10:01:00Z",
      "updatedAt": "2026-12-08T10:08:10Z",
      "activeDurationSeconds": 430,
      "billingMinutes": 8,
      "jobsStatus": "complete",
      "jobs": [
        {
          "id": 24680,
          "name": "test",
          "status": "completed",
          "conclusion": "success",
          "startedAt": "2026-12-08T10:01:00Z",
          "completedAt": "2026-12-08T10:08:10Z",
          "durationSeconds": 430,
          "billingMinutes": 8
        }
      ],
      "htmlUrl": "https://github.com/appnextil/nextil-web-frontend/actions/runs/123456789"
    }
  ]
}
```

`displayTitle` vem de `display_title`; se ausente, usa a mensagem do commit (`head_commit.message`), depois o SHA curto, e por último o número da run. O dashboard pode abreviar o SHA, mas o JSON conserva o SHA completo.

`activeDurationSeconds` é a diferença entre `startedAt` e `updatedAt` para runs em andamento, ou entre `startedAt` e `updatedAt` para runs concluídas, limitada a zero quando uma data estiver ausente ou inválida. Ela representa o tempo de parede da execução, não a soma de paralelismo. Runs sem `startedAt` exibem duração indisponível.

## Cálculo de minutos faturáveis

Para cada job com `started_at` e `completed_at`, calcular:

```text
job.durationSeconds = max(0, completed_at - started_at)
job.billingMinutes = ceil(job.durationSeconds / 60)
run.billingMinutes = sum(job.billingMinutes para todos os jobs com duração válida)
```

O arredondamento ocorre por job, antes da soma. Um job de 61 segundos contribui com 2 minutos. Jobs sem início ou término não entram na soma; se houver qualquer falha de paginação/consulta de jobs, o total da run fica `null` em vez de parcial. Para jobs ainda em andamento, a duração e os minutos usam `fetchedAt` como término provisório e o campo `jobsStatus` fica `partial`; a próxima sincronização recalcula o total.

O painel rotula o valor como **Minutos faturáveis estimados (jobs)**. Esse cálculo mede minutos de execução sem aplicar multiplicadores de macOS/Windows nem a política comercial da conta, portanto não deve ser somado ao card de billing como se fosse a mesma métrica.

## Paginação, limites e retenção

- Consultar runs com `per_page=100`, seguindo cabeçalho `Link` até 200 runs por repositório ou até encontrar uma run iniciada há mais de 30 dias. O limite de 200 evita crescimento ilimitado do JSON e mantém o período recente para investigação.
- Consultar todos os jobs de cada run incluída, também com `per_page=100`. Não truncar jobs, pois isso alteraria os minutos calculados.
- A lista final é globalmente ordenada por `startedAt` decrescente. O frontend não pagina pela API; pagina localmente em páginas de 50 linhas, mantendo filtros e ordenação.
- Aplicar no máximo quatro requisições simultâneas por repositório para jobs e processar repositórios sequencialmente. Em `403`/`429`, respeitar `Retry-After` quando presente; sem esse cabeçalho, aguardar até o horário `X-RateLimit-Reset` antes de uma única nova tentativa.
- Se ainda houver rate limit após a tentativa, registrar o erro do repositório e encerrar a sincronização como falha, sem publicar um arquivo parcialmente atualizado.

## Erros e observabilidade

| Situação | Comportamento |
| --- | --- |
| `MONITORED_REPOSITORIES` ausente ou vazio | Falhar o job antes de chamadas HTTP. |
| Token ausente, 401 ou 403 | Falhar a sincronização e registrar somente código, endpoint e repositório, nunca o token ou corpo sensível. |
| Repositório 404 | Registrar erro identificando o repositório e falhar a publicação, pois a cobertura deixou de ser completa. |
| Erro 5xx ou rede | Uma repetição com espera exponencial curta; se persistir, falhar sem substituir o JSON publicado. |
| Run sem datas necessárias | Publicar a run com campos de duração/minutos indisponíveis quando aplicável. |
| Jobs de uma run indisponíveis | Publicar a run com `billingMinutes: null`; a sincronização termina com falha para evitar publicar cobertura incompleta. |
| JSON inválido ou schema inesperado | Falhar antes de substituir `workflow-runs.json`. |

O script deve escrever contagens por repositório, número de runs, número de jobs e tempo de sincronização. Os logs não devem imprimir respostas completas da API, títulos de commits ou valores de segredos. O JSON publicado expõe apenas metadados que já são visíveis a quem tem acesso aos runs; como Pages é pública hoje, a implementação deve confirmar que essa exposição é aceitável antes de ativar a nova área.

## Interface do dashboard

Adicionar uma seção “Execuções de workflows” após os indicadores existentes. A tabela terá as colunas: **Repositório**, **Workflow**, **Título/commit**, **Branch**, **Gatilho**, **Status**, **Duração ativa** e **Minutos faturáveis**. A linha abre `htmlUrl` em nova aba. O estado vazio informa que não há runs no período retido; o estado de erro mostra a data da última sincronização e os repositórios afetados, sem esconder os dados válidos já publicados.

Status usa `status` e `conclusion`: em andamento, sucesso, falha, cancelado, pulado e demais valores que a API retornar. Não reduzir estados desconhecidos a sucesso/falha.

## Testes de aceitação

A implementação futura deve cobrir, no mínimo:

1. Fixture com runs de `development`, `main`, PR, `schedule`, `workflow_dispatch` e `push`, verificando que nenhuma run é filtrada e que cada categoria é atribuída corretamente.
2. Cálculo com jobs de 0, 1, 59, 60 e 61 segundos, verificando arredondamento por job e soma da run.
3. Run com jobs paralelos, confirmando que duração ativa usa tempo de parede e minutos somam todos os jobs.
4. Run em andamento, verificando o uso de `fetchedAt` e `jobsStatus: "partial"`.
5. Run sem `started_at` ou `completed_at`, verificando campos indisponíveis sem valores negativos.
6. Paginação de runs e jobs com mais de 100 itens, incluindo respeito ao teto de 200 runs por repositório.
7. Erros 401, 403, 404, 429, 5xx, timeout e schema inválido, verificando que o arquivo anterior não é substituído.
8. Contrato do JSON publicado e renderização da tabela com filtros, paginação local, estado vazio e estado de erro.
9. Regressão do dashboard de billing existente, garantindo que `usage.json` e seus cards permaneçam inalterados.

## Fora de escopo

- Cobrança oficial por run ou reconciliação automática com a fatura.
- Histórico superior a 30 dias ou mais de 200 runs por repositório.
- Alertas, exportação CSV, autenticação do Pages ou alteração dos workflows dos repositórios monitorados.
