# county-campaign-builder

> 🇧🇷 PT-BR | 🇺🇸 [EN](README.md)

[![CI](https://github.com/fgm9000/county-campaign-builder/actions/workflows/ci.yml/badge.svg)](https://github.com/fgm9000/county-campaign-builder/actions/workflows/ci.yml)
[![CodeQL](https://github.com/fgm9000/county-campaign-builder/actions/workflows/codeql.yml/badge.svg)](https://github.com/fgm9000/county-campaign-builder/actions/workflows/codeql.yml)
[![Pages](https://github.com/fgm9000/county-campaign-builder/actions/workflows/pages.yml/badge.svg)](https://fgm9000.github.io/county-campaign-builder/)
[![Cobertura](https://img.shields.io/badge/cobertura-100.0%25-brightgreen)](quality-baseline.json)
[![Testes](https://img.shields.io/badge/testes-260%20passando-brightgreen)](quality-baseline.json)
[![Licença: PolyForm Noncommercial](https://img.shields.io/badge/licen%C3%A7a-PolyForm%20Noncommercial-blue)](LICENSE)

**Onde captar leads de troca de telhado, o que dizer lá e como qualificar, sem inventar o que o dado não diz.**

Num negócio pay-per-lead, o comprador paga um valor fixo por lead de troca de telhado. Comprar cliques num condado onde cada lead custa mais que isso dá prejuízo. Esta demo compara até três condados dos EUA com **os seus números**, mostra o que há de incomum nas tempestades de cada um e transforma isso em **ângulos de anúncio para testar contra um controle**.

> Prova de conceito de portfólio, não é produto de cliente. Não foi validada com tráfego real, e o autor não tem experiência própria no mercado de telhados dos EUA. A tela marca cada exemplo salvo com a origem (`simulated`, texto simulado, ou `live`, saída do modelo) e a data. Uma pessoa revisa cada texto antes de usar.

**Experimente:** [fgm9000.github.io/county-campaign-builder](https://fgm9000.github.io/county-campaign-builder/)

---

## O fluxo

### 1. Vale a pena? (só código)

Você informa quanto o comprador paga por lead, a conversão média das suas landing pages e quanto ela varia, o percentual de leads aceitos e o custo por clique de cada condado, copiado do Keyword Planner ("Top of page bid", faixa baixa e alta). Nada é buscado no Google Ads.

- Conversão efetiva = conversão × percentual aceito, em três pontos: abaixo, na média e acima.
- Custo por lead = custo por clique ÷ conversão efetiva. Maior custo por clique coberto = valor do lead × conversão efetiva.
- **Verde:** até o pior caso cabe no valor do lead. **Amarelo:** só o melhor caso cabe. **Vermelho:** nenhum cabe.

Exemplo com os valores que a tela preenche (lead a US$ 125, 6% ± 20%, todos os leads aceitos):

| Condado | Custo por clique | Maior clique coberto (4,8% / 6% / 7,2%) | Resultado |
|---|---:|---:|---|
| Dallas County, TX (`48113`) | US$ 2,00–4,00 | US$ 6,00 / 7,50 / 9,00 | 🟢 Verde |
| Pinellas County, FL (`12103`) | US$ 4,50–9,00 | US$ 6,00 / 7,50 / 9,00 | 🟡 Amarelo |
| Cook County, IL (`17031`) | US$ 11,00–15,00 | US$ 6,00 / 7,50 / 9,00 | 🔴 Vermelho |

Os custos por clique acima são ilustrativos, não são dado de mercado. **Condado vermelho não recebe anúncios**: o servidor recusa o pedido e informa a conversão que seria necessária. Os condados aparecem lado a lado, sem ranking e sem recomendação.

### 2. O que acontece lá? (só código)

Duas camadas que nunca são somadas nem comparadas:

| Camada | Fonte | Responde | Período |
|---|---|---|---|
| Histórica | NOAA Storm Events, com o Censo ACS para o porte do condado | O que é incomum aqui? | 2020–2024 |
| Recente | Iowa Environmental Mesonet, relatos preliminares do NWS | O que aconteceu há pouco, e quando? | Últimos 12 meses |

Um tipo de tempestade (granizo, vento severo, tornado, tropical) se destaca quando o condado teve **mais dias dele que 90% dos condados de porte parecido**, no máximo três por condado. Dallas se destaca em granizo (34 dias, acima de 98,2% dos 282 condados com 100 mil domicílios ou mais); Pinellas em eventos tropicais e tornados; Cook em vento, granizo e tornados.

### 3. O que dizer e como qualificar (o modelo escreve, o código confere)

Para um condado que fecha a conta, o modelo escreve:

- **um conjunto de anúncios por ângulo** (3 títulos e 1 descrição), recebendo um fato escrito pelo código;
- **um controle** que só conhece o condado e a vertical, para cada ângulo ter contra o que ser testado;
- um **título de landing page** e **perguntas de qualificação** (proprietário, idade do telhado, dano, troca ou reparo, pedido ao seguro).

O código recusa o texto que quebra uma regra e pede **uma reescrita**. O que continuar falhando fica marcado como `rejected` e vai para a lista de revisão.

| O código recusa | O código manda para uma pessoa |
|---|---|
| Afirmar que o telhado de quem lê está danificado, velho ou falhando (anúncio pergunta ou convida) | Oferta de inspeção ou orçamento grátis |
| Promessa de telhado grátis, cobertura de seguro, sinistro ou franquia | "Especialista", "licenciado", "confiável", "sem compromisso" e afins |
| Seguro como assunto no anúncio; dizer que tempestades são frequentes | Menção a uma temporada |
| Telhado que "resiste" ou é "à prova" de clima | Garantias, preços e condições de fechamento |
| Tempestade recente sem relato daquele tipo nos últimos 90 dias | Tema de qualificação não coberto, títulos repetidos |
| Texto de ângulo que não cita o próprio clima, ou cita outro; campo entre colchetes, texto contra o Fair Housing, limite de caracteres | |

Os anúncios saem em inglês, para o mercado dos EUA. As regras estão em [`config/compliance.json`](config/compliance.json); a hipótese, a ressalva, o "nunca afirme" e a forma de teste de cada ângulo estão em [`config/angles.json`](config/angles.json). As regras são **baseadas em padrões de texto**: testes com o modelo real acharam frases que passaram e geraram regras novas, e outras vão existir. Checagem automática não é parecer jurídico.

O que o dado não diz aparece na tela: relato de tempestade não é dano em telhado, contagens favorecem condados populosos, casa antiga não significa telhado antigo e dado de condado não descreve quem lê o anúncio.

---

## Como funciona

```mermaid
flowchart LR
    A[Seus números] --> B[economics.py<br/>três cenários]
    B -->|vermelho| X[recusado]
    B -->|verde ou amarelo| C[signals.py + recent.py<br/>fatos escritos pelo código]
    C --> G
    subgraph G ["LangGraph, um condado"]
        direction LR
        D[write_ads por ângulo<br/>+ controle · Sonnet]
        E[write_intake · Haiku]
        F[review: regras,<br/>uma reescrita · Sonnet]
        D --> F
        E --> F
    end
    G --> H[Pacote do condado<br/>+ lista de revisão]
```

| Rota | Modelo | Proteção |
|---|---|---|
| `POST /v1/counties/compare` | nenhum | 30 pedidos/min por IP |
| `GET /v1/counties/{fips}/signals` | nenhum | 30 pedidos/min por IP (dividido com a comparação) |
| `POST /v1/counties/ads` | sim | código de acesso, 5/min por IP, 50/dia, um condado por pedido |

Detalhes em [`docs/architecture.pt-BR.md`](docs/architecture.pt-BR.md).

### Proteções do modo ao vivo

1. **Código de acesso** (`X-Access-Code`) comparado em tempo constante; códigos errados têm limite próprio por IP (5/min), então tentativa e erro não esgota a cota diária.
2. **Recusas no servidor** antes de qualquer chamada ao modelo: condado desconhecido, mais de um condado, condado que não fecha a conta.
3. **Sem URL livre**: as únicas chamadas externas são à API do modelo e ao serviço de relatos. O campo de observação livre dos relatos nunca é lido.
4. **Logs sem segredos nem dados pessoais**: uma linha JSON com evento, status, latência, código do condado e número de itens para revisão.

---

## Playbook sem código

Para quem quer o mesmo método numa planilha e numa janela de chat:

- [`playbook/README.md`](playbook/README.md) (em inglês): o passo a passo, os prompts usados pela aplicação e o checklist de revisão.
- [`playbook/auction-math.xlsx`](playbook/auction-math.xlsx): a conta com fórmulas vivas.

Os dois são gerados por `scripts/build_playbook.py`; um teste os compara com o código e confere as fórmulas da planilha contra `economics.py`.

---

## Stack, qualidade e decisões

| Camada | Escolha | ADR |
|---|---|---|
| Linguagem e ferramentas | Python 3.12, `uv`, Ruff, mypy `--strict`, Pytest, Pydantic v2 | [001](docs/decisions/001-stack-and-tooling.pt-BR.md) |
| Orquestração | LangGraph (`StateGraph` com ramos `Send` em paralelo) | [001](docs/decisions/001-stack-and-tooling.pt-BR.md) |
| LLM | `claude-sonnet-4-5` (anúncios e reescrita), `claude-haiku-4-5` (título e perguntas) | [009](docs/decisions/009-county-creative-brief.pt-BR.md) |
| Objetivo e guardrails | Seus números, fatos escritos pelo código, ângulos contra um controle | [009](docs/decisions/009-county-creative-brief.pt-BR.md) |
| Hospedagem e segurança | Cloud Run, deploy sem chave (WIF), Secret Manager, código de acesso, limites | [003](docs/decisions/003-cloud-run-security.pt-BR.md) |
| Avaliação | DeepEval: 5 métricas determinísticas e rascunhos adversariais na CI; juiz G-Eval sob demanda | [004](docs/decisions/004-llm-evaluation-strategy.pt-BR.md) |
| Frontend | Página estática bilíngue (EN/PT), CSP estrita, sem bundler | [005](docs/decisions/005-static-web-playground.pt-BR.md) |
| Dados de condado | ETL em Polars sobre NOAA Storm Events, mapa de zonas do NWS e Censo ACS | [006](docs/decisions/006-county-data-pipeline.pt-BR.md) |

- **Baseline de qualidade** ([`quality-baseline.json`](quality-baseline.json)): `260` testes passando (`0` pulados), `100,0%` de cobertura, `0` problemas no Ruff, `0` erros no mypy `--strict`, `0` supressões.
- **Dados:** `data/counties.parquet` tem 3.222 condados; a aplicação não precisa de chave do Censo nem baixa nada da NOAA em execução.
- **Para ler mais:** [PRD](docs/prd.pt-BR.md) · [Arquitetura](docs/architecture.pt-BR.md) · [Runbook de deploy](docs/deployment-runbook.pt-BR.md)

---

## Guia rápido para desenvolvimento

### Offline, com texto simulado (sem chaves, sem custo)

```bash
git clone https://github.com/fgm9000/county-campaign-builder.git
cd county-campaign-builder
uv sync

uv run pytest
uv run python scripts/quality_check.py
DEEPEVAL_TELEMETRY_OPT_OUT=1 uv run pytest evals/ -q

# API na porta 8077, aceitando a página local
FAKE_MODEL=1 CORS_ORIGINS=http://localhost:8090 \
  uv run uvicorn county_campaign_builder.api:create_app_from_env --factory --port 8077

# Página, em um segundo terminal. Para usar a API local, aponte apiUrl em
# web/config.json para http://localhost:8077 (não faça commit dessa troca).
uv run python -m http.server 8090 --directory web
```

Os sinais de tempestade consultam o serviço público de relatos mesmo nesse modo.

### Com os modelos reais

O modo ao vivo exige `ANTHROPIC_API_KEY` e `LIVE_ACCESS_CODE`; sem elas o servidor não sobe e informa o nome das variáveis que faltam.

```bash
FAKE_MODEL=0 uv run uvicorn county_campaign_builder.api:create_app_from_env --factory --port 8077

uv run python scripts/build_examples.py --live       # exemplos salvos da página (pago)
uv run python scripts/review_copy.py --live          # copy e lista de revisão de três condados (pago)
LIVE_EVAL=1 uv run pytest evals/test_copy_live.py -q # evals com juiz (pago)

uv run python scripts/build_examples.py              # exemplos offline
uv run python scripts/build_playbook.py
```

---

## Estrutura

```text
src/county_campaign_builder/
  models.py        contratos Pydantic v2 imutáveis
  county_data.py   agregação e leitura de NOAA Storm Events, zonas do NWS e Censo ACS
  economics.py     custo por lead, clique coberto e semáforo
  signals.py       destaques históricos contra condados de porte parecido
  recent.py        relatos recentes de tempestade do IEM (cache, tempo limite)
  angles.py        ângulos curados, fatos escritos pelo código e regra dos 90 dias
  copy_graph.py    fluxo LangGraph de um condado
  copy_prompt.py   prompts, usados também pelo playbook
  copy_client.py   cliente da Anthropic e substituto offline
  copy_checks.py   regras de texto e títulos repetidos
  copy_review.py   uma reescrita, depois recusa e lista de revisão
  domain.py        contratos de configuração, Fair Housing, colchetes, temas de qualificação
  llm.py           chamadas estruturadas à Anthropic
  api.py           rotas FastAPI, código de acesso, limites, logs JSON
  limits.py        limite por IP e cota diária
  settings.py      configuração tipada que nunca repete segredos
config/            vertical, ângulos e regras de texto
data/              counties.parquet e as fontes brutas da NOAA e do NWS
evals/             suítes DeepEval determinística e com juiz
playbook/          o método sem código
scripts/           tabela de condados, exemplos, playbook, revisão de copy, catraca, teste de fumaça
tests/             260 testes unitários, de integração, de divergência e dos scripts da página
web/               página estática (EN/PT)
docs/              PRD, ADRs 001–009, arquitetura, runbook
```

---

## Limitações e próximos passos

- **Sem tráfego real.** Qual ângulo vence e quanto o lead realmente converte só um teste com tráfego responde. A tela propõe o teste; não o executa.
- **Os seus números definem o resultado.** Os custos por clique são estimativas do Keyword Planner digitadas por você, e uma única conversão média vale para todos os condados. Não há integração com o Google Ads.
- **Só nível de condado.** O registro de um condado não diz qual rua foi atingida nem a idade de um telhado.
- **Relatos recentes são preliminares** e dependem de um serviço externo; quando ele falha, a tela avisa e mostra só o histórico.
- **Regras de texto por padrão** deixam passar frases. Uma pessoa lê cada texto.
- **A copy ao vivo exige código de acesso.** O acesso aberto com cache e cotas está planejado, não construído.
- **Uma vertical.** Só troca de telhado.

---

## Licença

[PolyForm Noncommercial 1.0.0](LICENSE) © 2026 Fabio Moura.
