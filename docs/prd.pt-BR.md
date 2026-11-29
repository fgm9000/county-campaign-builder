# PRD — county-campaign-builder

> 🇧🇷 PT-BR | 🇺🇸 [EN](prd.md) · Versão 2.0 · 2026-11-28 · Substitui a versão 1.0 de 2026-11-19 (ver [ADR 009](decisions/009-county-creative-brief.pt-BR.md))

## 1. Problema

Um negócio pay-per-lead vende cada lead de troca de telhado por um valor fixo. Quem compra o tráfego precisa decidir onde comprar cliques, o que dizer lá e como qualificar o lead. Um modelo de chat a quem se pede "uma campanha para este condado" entrega texto genérico, afirmações que ninguém conferiu e nenhuma conta sobre a campanha fechar.

## 2. Objetivo

Comparar condados com os números de quem anuncia e com dados públicos, e transformar o que se destaca em anúncios testáveis, sem inventar o que não se sabe.

- **Tipo:** prova de conceito de portfólio. Não é produto de cliente nem foi validada com tráfego.
- **Usuário:** quem opera tráfego pago de um negócio pay-per-lead de telhado.
- **Idioma:** tela em inglês e português; anúncios em inglês, para os EUA.

## 3. Fluxo

1. **Vale a pena?** A conta de até três condados com os números do usuário.
2. **O que acontece lá?** Sinais históricos e recentes de tempestade.
3. **O que dizer e como qualificar?** Anúncios por ângulo, um controle, título de landing page e perguntas.

Quanto o lead realmente converte só o tráfego real responde, e a tela diz isso.

## 4. Requisitos

### Conta e comparação (só código)

| ID | Requisito |
|---|---|
| R-01 | Entradas: valor do lead, conversão média, variação em torno dela (20% preenchido como exemplo), percentual aceito (opcional) e, por condado, custo por clique mínimo e máximo |
| R-02 | Três cenários (abaixo, média, acima), maior clique coberto em cada um, conversão de equilíbrio e resultado |
| R-03 | Até três condados lado a lado, sem chamada de modelo, ranking, nota ou recomendação |
| R-04 | Junto aos campos de custo por clique, instruir a copiar do Keyword Planner o lance de topo de página do condado, e dizer que é estimativa. Sem API do Google Ads |
| R-05 | Condado vermelho não gera anúncios nem perguntas. O servidor recalcula e recusa; a tela mostra a conversão necessária |
| R-06 | Valores de exemplo aparecem marcados como exemplo |

### Sinais (só código)

| ID | Requisito |
|---|---|
| R-07 | Comparar com condados do mesmo porte: menos de 10 mil domicílios, 10 mil a 100 mil, 100 mil ou mais |
| R-08 | Um tipo de tempestade se destaca acima de 90% do grupo, no máximo três por condado; zero nunca conta |
| R-09 | Histórico em dias com ocorrência, 2020–2024, da NOAA Storm Events |
| R-10 | Camada recente: últimos 12 meses de relatos preliminares, mostrada à parte, com dias, data do último e o aviso de relato preliminar |
| R-11 | Magnitude implausível é descartada e contada; o campo de observação livre nunca é lido |
| R-12 | Se o serviço de relatos falhar, mostrar só o histórico e avisar |

### Redação e conferência

| ID | Requisito |
|---|---|
| R-13 | Por ângulo: 3 títulos (30 caracteres) e 1 descrição (90), escritos a partir de um fato produzido pelo código |
| R-14 | O controle recebe só o condado e a vertical |
| R-15 | Um título de landing page e uma pergunta por tema obrigatório: proprietário, idade do telhado, dano, troca ou reparo, pedido ao seguro |
| R-16 | Anúncio pergunta ou convida e nunca afirma dano; sem promessa de telhado grátis, cobertura, sinistro ou franquia; sem afirmar frequência ou resistência ao clima |
| R-17 | Anúncio só fala em tempestade recente com relato daquele tipo nos últimos 90 dias |
| R-18 | Texto recusado é reescrito uma vez; o que continuar falhando fica marcado como recusado e listado para revisão |
| R-19 | Hipótese, ressalva, "nunca afirme" e forma de teste de cada ângulo são texto curado e versionado |
| R-20 | Título repetido entre condados é sinalizado |

## 5. Divisão de trabalho

| Quem | Responsabilidade |
|---|---|
| Código | A conta, os sinais, os fatos, as regras de texto, as recusas e a lista de revisão |
| Modelo | A redação dos anúncios, do título e das perguntas, a partir do que o código entrega |
| Pessoa | Os próprios números, a revisão de cada texto e o teste com tráfego real |

## 6. Requisitos não funcionais

- **Página pública:** estática, com exemplos salvos marcados com origem e data.
- **Copy ao vivo:** código de acesso, limite por IP e cota diária; um condado por pedido.
- **Teto do provedor:** limite mensal de gasto configurado no console do provedor.
- **Qualidade:** 100% de cobertura, nenhum problema de Ruff ou mypy, nenhuma supressão; evals determinísticos na CI.
- **Privacidade:** sem dados pessoais; logs sem segredos nem endereços.

## 7. Critérios de sucesso

| ID | Critério |
|---|---|
| S-01 | A comparação reproduz o exemplo do README; o pedido de um condado vermelho é recusado pelo servidor |
| S-02 | Os três condados de referência saem com conjuntos de ângulos diferentes |
| S-03 | Todo destaque e evento recente mostra período e fonte |
| S-04 | Nenhum título de ângulo se repete entre os condados de referência que geram anúncios |
| S-05 | Nenhum anúncio afirma dano, promete seguro ou sugere tempestade recente sem relato |

S-04 e S-05 dependem da redação do modelo: são medidos em rodadas reais, não garantidos pelos testes offline.

## 8. Fora de escopo

Outras verticais (venda de imóvel é uma possível segunda fase); integração com o Google Ads; afirmar que um período está acima do normal; nota única ou recomendação automática; medir desempenho; segmentação de público; publicar anúncios; contas ou banco de dados.

## 9. Próximo passo planejado

Copy ao vivo aberta, sem código de acesso, com cache de um dia por condado, cota diária, limite por visitante, chave dedicada do provedor com teto de gasto e selo de "não revisado". Planejado, não construído.

## 10. Premissas e riscos

| Item | Premissa | Risco |
|---|---|---|
| Mercado de telhado | Regras e temas são razoáveis para um primeiro teste | O autor não tem experiência própria nesse mercado nos EUA |
| Uma conversão | A mesma média vale para todos os condados | A diferença entre condados vem só do custo por clique |
| Nível de condado | O registro de tempestades orienta a mensagem | Não descreve uma rua nem um telhado |
| Regras de texto | Os padrões pegam as falhas conhecidas | Frases novas passam até virar regra |
| Relatos recentes | O serviço público segue disponível | A camada recente some quando ele falha |
