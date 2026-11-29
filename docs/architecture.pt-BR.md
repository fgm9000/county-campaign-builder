# Arquitetura — county-campaign-builder

> 🇧🇷 PT-BR | 🇺🇸 [EN](architecture.md) · Baseada nos ADRs [001](decisions/001-stack-and-tooling.pt-BR.md), [003](decisions/003-cloud-run-security.pt-BR.md) a [007](decisions/007-reuse-from-briefing-scout.pt-BR.md) e [009](decisions/009-county-creative-brief.pt-BR.md)

## 1. Visão geral

```mermaid
flowchart TB
    subgraph Navegador
        P[Página estática<br/>GitHub Pages · web/examples.json]
    end
    subgraph CloudRun[Cloud Run · 512 MB · mín 0 / máx 1 · timeout 120s]
        API[api.py<br/>código de acesso · limites · condado · bloqueio pela conta]
        ACC[economics.py<br/>conta]
        SIG[signals.py · recent.py<br/>duas camadas]
        G[copy_graph.py<br/>LangGraph · um condado]
        CD[(data/counties.parquet<br/>3.222 condados)]
        CFG[config/<br/>verticals · angles · compliance]
    end
    subgraph Externo
        LLM[Anthropic<br/>Sonnet 4.5 · Haiku 4.5<br/>ou o substituto offline]
        IEM[Iowa Environmental Mesonet<br/>relatos de tempestade]
        SM[Secret Manager]
    end
    P -- "comparação e sinais, sem código" --> API
    P -- "POST /v1/counties/ads<br/>X-Access-Code" --> API
    API --> ACC --> CD
    API --> SIG --> CD
    SIG --> IEM
    API --> G --> CFG
    G --> LLM
    SM -. "segredos como variáveis" .-> API
```

A página abre com exemplos salvos (`web/examples.json`), que não custam nada e aparecem marcados com origem e data. Comparar condados chama a API sem modelo. Escrever copy ao vivo chama o modelo e exige o código de acesso.

## 2. Rotas

| Rota | O que faz | Modelo | Proteção |
|---|---|---|---|
| `GET /health` | Verificação de vida | não | — |
| `POST /v1/counties/compare` | Conta de 1 a 3 condados, na ordem enviada | não | limite por IP |
| `GET /v1/counties/{fips}/signals` | Destaques históricos e atividade recente | não | limite por IP |
| `POST /v1/counties/ads` | Pacote de copy de exatamente um condado | sim | código de acesso, limite por IP e diário, checagem do condado e da conta |

## 3. Como um condado é escrito

```mermaid
sequenceDiagram
    participant U as Usuário
    participant A as API
    participant E as economics
    participant S as signals + recent
    participant G as grafo de copy
    participant M as Modelo

    U->>A: números + um condado + X-Access-Code
    A->>A: código, limite, condado existe
    A->>E: evaluate_county_account
    E-->>A: vermelho → HTTP 422, sem chamar o modelo
    A->>S: destaques + últimos 12 meses
    A->>G: CountySignals
    par um ramo por ângulo, mais o controle
        G->>M: write_ads (Sonnet)
    and
        G->>M: write_intake (Haiku)
    end
    G->>G: confere cada texto, repetições e nome do condado
    opt algo foi recusado
        G->>M: uma reescrita (Sonnet)
        G->>G: confere de novo, o que falhar fica recusado
    end
    G-->>A: CountyPackage com lista de revisão
    A-->>U: JSON
```

`compile_copy_graph` distribui com `Send`: um `write_ads` por ângulo e um para o controle (briefing `None`), além de `write_intake`. Todos os ramos se encontram em `review`, que trabalha o condado inteiro e por isso pega título repetido entre dois conjuntos. Falha do modelo se propaga e a API responde 502 sem detalhes internos.

## 4. Módulos

| Módulo | Responsabilidade |
|---|---|
| `models.py` | Contratos Pydantic v2 imutáveis: conta, sinais, briefing, pacote; Unicode NFC e formato do FIPS |
| `county_data.py` | Agregação em Polars de NOAA Storm Events, mapa de zonas do NWS e Censo ACS; leitura da tabela |
| `economics.py` | Custo por lead, clique coberto, semáforo, três cenários |
| `signals.py` | Regra de destaque: dias de tempestade acima de 90% dos condados de porte parecido |
| `recent.py` | Relatos recentes por estado: tempo limite de 30 s, cache do dia, magnitude implausível descartada, observação livre nunca lida |
| `angles.py` | Configuração curada dos ângulos, fatos escritos pelo código, permissão de 90 dias para falar em tempestade recente |
| `domain.py` | Contratos de configuração, Fair Housing, colchetes, padrões de revisão, temas de qualificação |
| `copy_checks.py` | Regras de texto de telhado, limites, clima do ângulo, títulos repetidos |
| `copy_review.py` | Uma reescrita do que foi recusado, recusa final e notas de revisão |
| `copy_prompt.py` | Construtores de prompt, usados também pelo playbook |
| `copy_client.py` | Protocolo `CopyClient`, cliente da Anthropic, substituto offline |
| `copy_graph.py` | Fluxo LangGraph e montagem do pacote |
| `llm.py` | Chamadas estruturadas à Anthropic: esquema JSON, validação, uma repetição, erros encapsulados |
| `limits.py` | Janela deslizante por IP e cota diária; último salto do `X-Forwarded-For` |
| `settings.py` | Configuração tipada; o modo ao vivo exige os dois segredos; erro de validação nunca repete valores |
| `api.py` | Rotas, proteções, CORS e logs |

O modelo entra pelo protocolo `CopyClient`, injetado em `CopyDependencies`, de modo que o fluxo e os evals rodam offline.

## 5. Dados

- **Camada histórica (ADR 006):** `scripts/build_county_table.py` lê NOAA Storm Events 2020–2024 (granizo de 1 polegada ou mais, vento de tempestade de 50 nós ou mais, tornados, eventos tropicais; registros por zona valem para os condados da zona) e o Censo ACS de 5 anos 2020–2024, e grava `data/counties.parquet`: 3.222 condados, 21 colunas, 130.709 bytes. Os eventos são contados como registros e como dias distintos. A chave do Censo é usada só por esse script; `--reuse-census` recalcula as colunas de tempestade sem ela. Algumas colunas do Censo da primeira versão continuam na tabela e não são usadas pela tela.
- **Camada recente:** Iowa Environmental Mesonet, relatos preliminares dos últimos 12 meses, filtrados pelo código UGC do condado. Granizo de 1 a 8 polegadas, rajada de 58 a 250 milhas por hora, tornado, ciclone tropical; dano por vento à parte. Falha devolve a camada como indisponível e não fica em cache.
- As duas camadas têm campos separados em `CountySignals` e nunca são somadas.

## 6. Guardrails

| Risco | Proteção |
|---|---|
| Gastar num condado que não se paga | O servidor refaz a conta e recusa antes de chamar o modelo |
| Fato inventado | O modelo não afirma fatos: o código escreve as frases; o prompt proíbe citar números |
| Afirmar dano, prometer cobertura, falar em frequência ou resistência | `config/compliance.json` → `roofing_copy`, uma reescrita, depois `rejected` |
| Tempestade apresentada como recente | Só com relato daquele tipo nos últimos 90 dias |
| Ângulo misturando clima ou genérico | Os títulos e a descrição do ângulo nomeiam o próprio clima e nenhum outro |
| Afirmação que só o comprador do lead confirma | Lista de revisão: serviço grátis, "especialista" ou "licenciado", temporada, garantias |
| Linguagem discriminatória sobre moradia | Padrões do Fair Housing em todo texto |
| Texto de terceiros no prompt | O campo de observação dos relatos nunca é lido |

## 7. Segurança e operação (ADR 003)

| Camada | Detalhe |
|---|---|
| Sem banco e sem dados pessoais | Tabela de condados só para leitura; uma linha JSON de log com evento, status, modo, latência, código do condado e itens para revisão |
| Código de acesso | Comparação em tempo constante; códigos errados limitados por IP (5/min), fora da cota principal |
| Limites | Copy: 5/min por IP e 50/dia. Comparação e sinais: 30/min por IP, 5.000/dia. 429 com `Retry-After` |
| Chamadas externas | API do modelo e uma URL fixa do serviço de relatos, com parâmetros montados do relógio do servidor e de um condado validado |
| Frontend | Content Security Policy estrita, texto inserido só com `textContent`, código de acesso mantido em memória |
| Deploy | GitHub Actions com Workload Identity Federation; a conta de execução lê só dois segredos; contêiner sem root |

## 8. Avaliação (ADR 004)

- **Na CI, offline (`evals/`):** `FactGroundingMetric`, `CopyRulesMetric`, `CompletenessMetric`, `QualificationCoverageMetric` e `ReviewHonestyMetric` nos três condados de referência e num condado sem ângulos; rascunhos adversariais que insistem em texto proibido; falhas injetadas que cada métrica precisa detectar.
- **Sob demanda (`LIVE_EVAL=1`):** modelos e relatos reais nos três condados, as mesmas métricas, um juiz G-Eval (`claude-opus-5-5`, limiar 0,7) e a checagem de que nenhum título de ângulo se repete entre condados.
- **Divergência:** `tests/test_drift.py` mantém os exemplos salvos em dia com o código; `tests/test_playbook.py` faz o mesmo com o playbook e confere as fórmulas da planilha contra `economics.py`.
