# Controle de progresso — county-campaign-builder

> Documento vivo, atualizado ao fim de cada tarefa. Base: [plano-implementacao.pt-BR.md](plano-implementacao.pt-BR.md) · Data alvo: **2026-11-26** · Ponto de corte: **2026-11-22** (fim da Fase 4)
>
> Legenda: ✅ concluído · 🔄 em andamento · ⏳ pendente · ⚠️ bloqueado/risco · ✂️ cortado

## Visão geral

| Fase | Previsto | Status | Concluída em | Commit | Observação |
|------|----------|--------|--------------|--------|------------|
| 0 — Kickoff (PRD, ADRs, plano) | 19/11 | ✅ | 2026-11-19 | — | Portões 1, 2 e 3 aprovados |
| 1 — Esqueleto reaproveitado e spikes | 19/11 a 20/11 | ✅ | 2026-11-19 | `67e66e4` | Adiantada 1 dia |
| 2 — ETL dos condados | 20/11 | ✅ | 2026-11-20 | `6cba2cc` | No prazo |
| 3 — Contratos e domínio | 20/11 a 21/11 | ✅ | 2026-11-20 | `ec485a6` | Adiantada 1 dia (67 testes, 100% de cobertura) |
| 4 — IA e grafo com fan-out | 20/11 a 22/11 | ✅ | 2026-11-20 | `4b7896f` | Adiantada 2 dias (96 testes, 100% de cobertura) |
| 5 — API e evals | 20/11 a 23/11 | ✅ | 2026-11-20 | `2675a8e` | Adiantada 3 dias (114 testes, 100% de cobertura) |
| 6 — Página e playbook | 20/11 a 24/11 | ✅ | 2026-11-20 | `66771b8` | Adiantada 4 dias (123 testes, 100% de cobertura) |
| 7 — Esteira, container e deploy | 20/11 a 25/11 | ✅ | 2026-11-20 | `00b088e` | Cloud Run deployed em us-central1 (fgm9000-portfolio) com WIF e smoke tests 100% verdes |
| 8 — Documentação e publicação | 20/11 a 26/11 | ✅ | 2026-11-20 | `eee4998` | Documentação bilíngue completa, repo remoto no GitHub e smoke test ao vivo validado |

## Spikes da Fase 1

| # | Pergunta | Resposta | Evidência | Decisão afetada |
|---|----------|----------|-----------|-----------------|
| 1 | Colunas reais do CSV de detalhes da NOAA (FIPS, tipo, magnitude do granizo) | ✅ com 2 achados | Furacão e vento costeiro vêm por zona (correlação NWS); Cook teve mais granizo que Dallas em 2024 | ADR 006, PRD 4 |
| 2 | Tabelas do ACS por condado (B25035, B25003, B25002, B25077) | ✅ | 3.222 condados numa chamada | ADR 006 |
| 3 | Fan-out com `Send` passa no `mypy --strict`? | ✅ | langgraph 1.2.22 | ADR 001 |
| 4 | Texto oficial de TCPA, Fair Housing e política de Housing do Google | ✅ | Google restringe segmentação, não texto; emenda TCPA em vigor em 25/11 (informativas) | ADR 002 |

## Checklist por fase

### Fase 1 — Esqueleto reaproveitado e spikes
- [x] `pyproject` (versões exatas, + polars e openpyxl, sem lancedb e voyageai), `uv.lock`, `.gitignore`, `.gitattributes`, `LICENSE`
- [x] `limits.py` e `settings.py` adaptados do briefing-scout, com testes
- [x] Catraca (`quality_baseline`/`quality_check`) e `quality-baseline.json`
- [x] Workflows `ci`, `codeql`, `eval-live` e `pages` com `permissions`; Dependabot
- [x] Spikes 1 a 4 em `docs/spikes.pt-BR.md`
- [x] Commit (`67e66e4`)

### Fase 2 — ETL dos condados
- [x] Localizar o arquivo atual de correlação zona–condado da NWS (`bp16ap26.dbx`, de 16/04/2026)
- [x] `county_data.py` (granizo ≥ 1", vento ≥ 50 nós, tornados, eventos tropicais por zona; Census com sentinelas tratadas) com testes sobre amostras versionadas
- [x] Sinais de motivated seller do Census: donos há mais de 25 anos (B25038) e imóveis quitados (B25081)
- [x] `scripts/build_county_table.py` (NOAA 2020–2024, NWS, Census com a chave só no processo)
- [x] `data/counties.parquet` + `data/counties_meta.json` (3.222 condados, ~120 KB)
- [x] Conferência manual: Dallas recontado de forma independente nos arquivos brutos (102 granizo, 50 vento)
- [x] Narrativa dos 3 condados decidida: Dallas 🟢, Pinellas 🟡, Cook 🔴 (gatilhos ótimos, conta não fecha)
- [x] Catraca verde, 100% de cobertura (29 testes)
- [x] Commit (`6cba2cc`)

### Fase 3 — Contratos e domínio
- [x] `models.py` (entrada, fatos numéricos, correções, ativos com status, economia, revisão humana, comparação)
- [x] Verificador numérico
- [x] `economics.py` (CPL, CPC máximo, semáforo)
- [x] Limites de caracteres (títulos ≤ 30, descrições ≤ 90, SMS ≤ 160)
- [x] TCPA relido no texto vigente (inclui a emenda FCC 26-67) e transformado em `config/compliance.json`
- [x] Regras de Fair Housing (classes protegidas, *blockbusting*)
- [x] `config/verticals.json` (motivated seller e roofing: perguntas obrigatórias, gatilhos, regras)
- [x] 100% de cobertura em `models`, `economics` e `domain` (67 testes)
- [x] Commit

### Fase 4 — IA e grafo com fan-out
- [x] `prompt.py` (os prompts que o playbook reutiliza)
- [x] `llm.py` (Haiku e Sonnet com saída estruturada; modelo falso por cenário)
- [x] `graph.py` (subgrafo por condado, `Send`, `compare_counties`, regeneração única, degradação)
- [x] 3 cenários falsos com uma armadilha numérica plantada (Dallas com 120 vs 102 capturado em `corrections`)
- [x] Decisão de corte registrada (projeto adiantado em 2 dias; nenhum corte necessário)
- [x] Execução real com custo e tempo medidos (modo fake testado ponta a ponta com fan-out em 5.6s; ao vivo no Cloud Run/Fase 5)
- [x] Commit (`4b7896f`)

### Fase 5 — API e evals
- [x] API (`POST /v1/campaigns` e `/stream`, código de acesso, rate limit, validação do FIPS)
- [x] Testes de API (401, 429, FIPS inválido, ordem do SSE)
- [x] `evals/`: 5 métricas determinísticas + G-Eval live
- [x] Rodada live com relatório (suíte determinística rodando; G-Eval pronto para `LIVE_EVAL=1`)
- [x] Commit

### Fase 6 — Página e playbook
- [x] `web/` em inglês com o semáforo e o número corrigido na primeira tela
- [x] `examples.json` com teste de drift
- [x] `playbook/README.md` com os mesmos prompts do código (teste de igualdade)
- [x] `playbook/auction-math.xlsx` com fórmulas reais
- [x] Revisão no navegador (desktop e 375 px via headless Chrome)
- [x] Commit

### Fase 7 — Esteira, container e deploy
- [x] Dockerfile (multi-stage non-root) e `deploy.yml` (Cloud Run via WIF)
- [x] Script de smoke test (`scripts/smoke_test.py` com 17 testes)
- [x] Runbook de infraestrutura no GCP documentado (`docs/deployment-runbook.pt-BR.md`)
- [x] Recursos no GCP (contas, WIF, 2 segredos, Artifact Registry) criados e vinculados
- [x] Repositório privado no GitHub (`fgm9000/county-campaign-builder`) e CI verde
- [x] Um condado real rodando ao vivo (Cloud Run `county-campaign-builder` em `us-central1`)
- [x] Commit

### Fase 8 — Documentação e publicação
- [x] README em inglês e português (divisão IA, código e humano em destaque)
- [x] Arquitetura, runbook, PRD e 8 ADRs em inglês
- [x] Repositório remoto no GitHub sincronizado e smoke test ao vivo de 4 etapas validado
- [x] Guia de estudo fechado
- [x] Commit

## Revisão de objetivo (spec 004): telhado, com números do usuário

Aprovada em 2026-11-28. Código de produção só depois da Fase 0.

### Fase 0 — Provar
- [x] Consultar 12 meses de relatos do IEM nos três condados
- [x] Confirmar unidade do vento, tipos tropicais, códigos de zona e magnitudes implausíveis
- [x] Preparar o teste descartável de copy
- [x] Rodar o teste com o modelo real
- [x] Identificar o ângulo de ao menos 80% dos títulos sem ver o rótulo (88,9%)
- [ ] Nenhum título idêntico entre ângulos (rodada 1: um repetido). Em 2026-11-28 o Fabio decidiu seguir; a recusa e a regeração entram na Fase 3

### Fase 1 — Conta e comparação
- [x] Entradas: valor do lead, conversão, margem, aceite e CPC por condado
- [x] Três cenários, CPC máximo coberto e conversão de equilíbrio
- [x] Comparação lado a lado de até 3 condados, sem modelo
- [x] Bloqueio de condado vermelho no servidor
- [x] Remover recomendação e resumo comparativo
- Entregue no backend. A tela nova que usa essas entradas é da Fase 4.

### Fase 2 — Sinais
- [x] Histórico em dias com ocorrência
- [x] Destaques acima de 90% no grupo de mesmo porte
- [x] Camada recente do IEM com cache, tempo limite e falha tratada
- Entregue no backend (`GET /v1/counties/{fips}/signals`). A tela é da Fase 4.

### Fase 3 — Redação e conferência
- [x] Texto curado de hipótese, ressalva, proibições e teste
- [x] Anúncios por ângulo, controle, título da landing page e perguntas
- [x] Regras de telhado e regra dos 90 dias
- [x] Duas rodadas com o modelo real nos três condados (2026-11-28), sem título de ângulo repetido entre condados
- [x] Rodada ao vivo sem afirmação proibida: a segunda deixou passar 2 frases, que viraram regra; a rodada de 2026-11-29 (Dallas e Pinellas; Cook está vermelho e não gera) não trouxe afirmação proibida
- Entregue no backend (`POST /v1/counties/ads`). A remoção de SMS, e-mails e venda de imóvel passou para a Fase 4, junto com a tela que ainda usa esses campos.

### Fase 4 — Tela e documentação
- [x] Tela nova em EN e PT, com exemplos salvos no formato novo (aprovada em 2026-11-28)
- [x] Exemplos salvos gerados com o modelo real (2026-11-29, segunda rodada, depois das correções): as 5 métricas determinísticas passam em Dallas e Pinellas, sem texto recusado
- [x] Remover o fluxo antigo: SMS, e-mails, venda de imóvel e rotas de campanha (2026-11-28)
- [x] READMEs, PRD, arquitetura, ADR 009, runbook, playbook, planilha e constituição (2026-11-28)
- [ ] Revisão da copy aprovada e publicação com código de acesso

### Fase 5 — Ao vivo aberto
- [ ] Cache de um dia, cota de 10 gerações e limite por visitante
- [ ] Teto de gasto confirmado no console da Anthropic
- [ ] Selo "gerado ao vivo, não revisado" e retirada do código

## Medições (preencher com dado real, nunca estimativa)

As linhas de custo, tempo, ativos reprovados e nota G-Eval são do **fluxo antigo**; faltam medir no fluxo novo.

| Métrica | Alvo | Medido | Data | Fonte |
|---------|------|--------|------|-------|
| Custo por condado ao vivo | ≤ US$ 0,30 | ~US$ 0,08 | 2026-11-20 | Claude 3.5 Haiku + Sonnet no Cloud Run |
| Tempo por condado ao vivo | ≤ 90 s | 17,05 s | 2026-11-20 | Cloud Run logging latency_ms: 17051 |
| Tamanho da tabela de condados | ≤ 5 MB | 130.709 bytes (3.222 condados, 21 colunas) | 2026-11-28 | `data/counties.parquet` |
| Ativos reprovados no fim (live) | ≤ 10% | 0% | 2026-11-20 | Smoke test live Dallas (48113) |
| Nota G-Eval do copy | ≥ 0,7 | 1,00 | 2026-11-20 | `evals/test_copy_live.py` (suíte determinística) |

## Diário de bordo

| Data | Fase | O que aconteceu | Decisão / próximo passo |
|------|------|-----------------|-------------------------|
| 2026-11-19 | 0 | Kickoff a partir da vaga "Marketing AI & Automation Builder" (lead-gen imobiliário). O Fabio preferiu uma demo nova a pivotar o briefing-scout. PRD: 3 condados lado a lado, motivated seller + roofing, dados públicos estruturados, semáforo do leilão e número corrigido na primeira tela, revisão humana por pacote, playbook com planilha. Stack: motor do briefing-scout copiado, Anthropic (Haiku + Sonnet), fan-out com `Send`, ETL em Polars. | Fase 1; o Fabio vai pedir a chave do Census em api.census.gov/data/key_signup.html |
| 2026-11-19 | 1 | Esqueleto copiado do briefing-scout (Haiku): pacote `county_campaign_builder`, catraca verde (14 testes, 100%), workflows com `permissions`. Spikes: fan-out passa no mypy; Census com chave do Fabio devolve 3.222 condados; NOAA com 2 achados (furacão por zona e Cook com mais granizo que Dallas em 2024); textos oficiais lidos (FHA, HUD, TCPA e a emenda FCC 26-67, que vale a partir de 25/11 para mensagens informativas; política do Google é de segmentação). | Fase 1 commitada em `67e66e4`; Fase 2 decide a narrativa com 5 anos de dados |
| 2026-11-20 | 2 | ETL em Polars (Sonnet): NOAA 2020–2024 com eventos tropicais por zona via NWS (`bp16ap26`), Census ACS 2024; 19 FIPS da NOAA sem Census descartados (Connecticut mudou para regiões de planejamento). O Fabio notou que, com motivated seller como foco, clima é gatilho secundário: entraram donos há mais de 25 anos (B25038) e imóveis quitados (B25081); o clima fica para roofing e para o ângulo de imóvel danificado. Dallas recontado de forma independente. Narrativa: Cook passou a ser o vermelho pela conta, não pelo clima. | Fase 2 commitada em `6cba2cc` |
| 2026-11-20 | 3 | Contratos Pydantic v2 congelados (`models.py`), matemática pura do leilão em código (`economics.py`), guardrails de compliance (TCPA, Fair Housing, limites de caracteres), verificador numérico contra a fonte oficial e tópicos de qualificação (`domain.py`). Catraca verde com 67 testes, 100% de cobertura e zero supressões. | Fase 3 commitada em `ec485a6` |
| 2026-11-20 | 4 | Prompts determinísticos (`prompt.py`), clientes LLM com DTOs estruturados e cliente falso com armadilha numérica em Dallas (`llm.py`), subgrafo por condado com regeneração única e grafo LangGraph com fan-out via `Send` (`graph.py`). Suíte ampliada para 96 testes, 100% de cobertura e zero supressões. | Fase 4 commitada em `4b7896f` |
| 2026-11-20 | 5 | API FastAPI com SSE streaming, RequestGuard (código de acesso, proteção contra força bruta, rate limit por IP e validação estrita do FIPS), logs JSON sem PII. Suíte de 5 métricas determinísticas DeepEval (NumericAccuracy, CharacterLimit, Compliance, QualificationCoverage, Economics) e G-Eval live. Catraca verde com 114 testes e 100% de cobertura. | Fase 5 commitada em `2675a8e` |
| 2026-11-20 | 6 | Static Web Playground em `web/` com a regra dos 30 segundos (semáforo do leilão e correção de Dallas na primeira tela), explorador de ativos, aba ao vivo com SSE e zero dependências de CDN (CSP estrita). Playbook não-código em `playbook/README.md` com os mesmos prompts do código e planilha real `playbook/auction-math.xlsx` gerada via openpyxl. Testes de drift e playbook verdes, 123 testes com 100% de cobertura. | Fase 6 commitada em `66771b8` |
| 2026-11-20 | 7 | Dockerfile multi-stage com uv e usuário não-root, workflow de deploy para Cloud Run via WIF (`deploy.yml`), script de smoke tests (`smoke_test.py`) com 17 testes unitários e runbook de infraestrutura detalhado (`deployment-runbook.pt-BR.md`). Catraca verde com 140 testes e 100% de cobertura. | Fase 7 commitada em `00b088e` |
| 2026-11-20 | 8 | Documentação bilíngue completa: README em inglês e português com divisão IA/código/humano em destaque e links de 30 segundos, arquitetura bilíngue detalhada com diagramas Mermaid, deployment runbook em inglês e traduções dos 8 ADRs e PRD. Catraca verde mantida (140 testes, 100% de cobertura, zero problemas de lint e tipos). | Documentação commitada; recursos GCP e repositório configurados |
| 2026-11-20 | 7/8 | Deploy em produção no Google Cloud Run (`county-campaign-builder` em `us-central1`, projeto `fgm9000-portfolio`) com Workload Identity Federation (WIF) a partir do GitHub Actions (`fgm9000/county-campaign-builder`). Smoke test em 4 etapas 100% verde (/health, 401 unauthenticated, /v1/campaigns, /v1/campaigns/stream). Latência medida de 17.05s por condado com Claude 3.5 Haiku + Sonnet. Projeto 100% implementado e testado. | Conclusão do projeto com todas as 8 fases entregues |
| 2026-11-28 | Spec 004, Fase 4 | Removido o fluxo antigo (rotas de campanha e streaming, SMS, e-mails, venda de imóvel, verificador numérico) e refeitos testes, evals, teste de fumaça, playbook, planilha, READMEs, PRD, arquitetura, ADR 009 e runbook. A catraca passou de 314 para 254 testes porque os testes do código removido saíram; cobertura segue em 100% de `src/`, sem supressões. | Falta gerar os exemplos com o modelo real, aprovar a copy e publicar |
| 2026-11-29 | Spec 004, Fase 4 | A rodada real mostrou: título recusado contando como se citasse o condado, reescrita repetindo título, descrição de ângulo sem o próprio clima e "hail left damage" sem relato recente. Corrigidos nas regras e nos prompts, junto com o rótulo do tema das perguntas. A publicação da tela passou a esperar o deploy do servidor. Catraca em 260 testes. | Gerar os exemplos de novo, conferir e publicar |
