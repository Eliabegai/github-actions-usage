# GitHub Actions Usage (GitHub Pages)

Dashboard estático com minutos de GitHub Actions da organização: usados, incluídos, restantes, ritmo do mês, **minutos por repositório**, minutos por dia e custo por produto.

Os dados **não** são buscados no browser. Um workflow usa um PAT, gera `data/usage.json` e publica a pasta `site/` no **GitHub Pages**.

## Pré-requisitos

1. Publicar esta pasta como **repositório próprio** no GitHub (recomendado), ou garantir que o workflow rode neste repo.
2. Conta **owner** ou **billing manager** da org para criar o PAT.
3. Pages com source **GitHub Actions**.

## Setup

### 1. Secrets e variáveis

No repositório: **Settings → Secrets and variables → Actions**

| Tipo | Nome | Valor |
|------|------|--------|
| Secret | `BILLING_PAT` | PAT de um owner/billing manager da org |
| Secret | `ACTIONS_READ_PAT` | PAT somente leitura para listar runs e jobs dos repositórios monitorados |
| Variable | `ORG_SLUG` | Slug da org (ex.: `appnextil`) |
| Variable | `MONITORED_REPOSITORIES` | CSV obrigatório dos nomes de repositórios relativos à organização (ex.: `nextil-web-frontend,nextil-web-backend`) |
| Variable | `PUBLISH_WORKFLOW_RUNS` | Use exatamente `true` somente após aprovar a exposição pública dos dados de runs |
| Variable | `INCLUDED_MINUTES` | Cota mensal do plano (opcional; default `3000`) |

> Nomes de secret/variable **não podem** começar com `GITHUB_`.

#### PAT

A API antiga `/settings/billing/actions` foi **descontinuada**. O workflow usa:

`GET /organizations/{org}/settings/billing/usage/summary?product=actions`

Em **GitHub → Settings → Developer settings → Personal access tokens**:

- Conta precisa ser **owner** ou **billing manager** da org.
- Classic: escopos `read:org` (e permissão de billing); fine-grained: Administration da org (read).
- Preferir token com expiração e rotação periódica.
- **Não** use o `GITHUB_TOKEN` padrão do workflow — ele não acessa billing.

#### PAT de leitura de Actions

`ACTIONS_READ_PAT` é independente do token de billing e só consulta runs e jobs dos itens em `MONITORED_REPOSITORIES`. Para um PAT classic, use o escopo `repo` quando os repositórios forem privados. Para um fine-grained PAT, conceda acesso a cada repositório monitorado e a permissão **Actions: Read**. Use expiração e rotação periódica.

`PUBLISH_WORKFLOW_RUNS=true` é uma aprovação explícita para publicar `workflow-runs.json` no Pages público. Esse arquivo expõe nomes de repositórios, branches, títulos/commits, status e URLs de runs. Enquanto a variável não for exatamente `true`, o workflow mantém a sincronização de billing e não consulta nem publica runs.

Os minutos de jobs são uma estimativa por execução: cada job é arredondado para cima antes da soma e o cálculo não inclui multiplicadores de sistema operacional, créditos, descontos ou atrasos de fatura. O resumo de billing continua sendo a fonte oficial consolidada da organização.

### 2. Habilitar GitHub Pages

1. **Settings → Pages**
2. **Build and deployment → Source**: **GitHub Actions**
3. Rode o workflow **Update usage and deploy Pages** (aba Actions → Run workflow)

A URL fica em geral:

`https://<user-ou-org>.github.io/<repo>/`

### 3. Sincronização

| Ação | O que faz |
|------|-----------|
| Cron a cada 6h | Busca billing e redeploy |
| `workflow_dispatch` | Atualização manual na aba Actions |
| Botão **Atualizar na tela** | Só relê o JSON já publicado (cache-bust) |
| Botão **Sincronizar com GitHub** | Abre a página do workflow para rodar de novo |

## Status (ritmo do mês)

- **OK** — uso alinhado ou abaixo do esperado (`dia / dias_do_mês`)
- **Atenção** — uso real > esperado × 1.2
- **Crítico** — ≥ 90% da cota ou uso > esperado × 1.5

## Estrutura

```
github-actions-usage/
├── index.html
├── styles.css
├── app.js
├── favicon.svg
├── data/usage.json          # placeholder local; produção vem do workflow
├── scripts/build-usage.py   # agrega summary + detail → usage.json
├── scripts/sync-workflow-runs.py # gera workflow-runs.json quando a publicação é aprovada
├── .github/workflows/
│   └── update-and-deploy.yml
└── README.md
```

## Desenvolvimento local

Sirva a pasta com qualquer static server e abra o browser:

```bash
cd github-actions-usage
python3 -m http.server 8080
# http://localhost:8080
```

Edite `data/usage.json` para simular números, ou regenere a partir de samples da API:

```bash
python3 scripts/fetch-billing-sample.py
python3 scripts/build-usage.py \
  --summary data/api-samples/appnextil__usage_summary_all.json \
  --detail data/api-samples/appnextil__usage_detail.json \
  --org appnextil \
  --out data/usage.json
```

## Como ler o dashboard

- **Quem gasta os minutos** — repositórios que consomem a cota de Actions. Badge `Cron diário` = gasto em quase todos os dias (schedule). Clique no nome para abrir a aba Actions do repo.
- **Minutos por dia** — picos (deploys) vs piso constante (cron).
- **Custo em US$** — o que entra na fatura. Code Quality é licença, não minutos.
- **Por SKU** — Actions Linux / storage / licenças.

A API de billing **não** devolve o workflow YAML. Para ver qual job gasta, abra o repositório no GitHub → Actions.

## Fora desta versão

- Alertas por e-mail/Slack
- Autenticação na Pages (página pública; trate a URL como interna)
