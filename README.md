# GitHub Actions Usage (GitHub Pages)

Dashboard estático com minutos de GitHub Actions da organização: usados, incluídos, restantes, ritmo do mês e breakdown por runner.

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
| Variable | `ORG_SLUG` | Slug da org (ex.: `appnextil`) |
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

Edite `data/usage.json` para simular números antes do primeiro deploy.

## Fora desta versão

- Alertas por e-mail/Slack
- Autenticação na Pages (página pública; trate a URL como interna)
