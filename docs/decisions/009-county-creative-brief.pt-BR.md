# ADR 009 — Seus números, sinais de tempestade e ângulos testáveis

> 🇧🇷 PT-BR | 🇺🇸 [EN](009-county-creative-brief.md) · Status: Aceito · Data: 2026-11-28 · Substitui o [ADR 002](002-core-architecture-and-guardrails.pt-BR.md) e o [ADR 008](008-playbook-and-spreadsheet.pt-BR.md)

## Contexto

A primeira versão gerava um pacote de campanha para venda de imóvel (gatilhos, perguntas, anúncios, SMS, e-mails) e decidia com custo por clique e conversão que não tinham origem. Apareceram três problemas:

1. O veredito dependia de entradas inventadas. Estimativas públicas de custo por clique e conversão variam demais para sustentar uma decisão.
2. Com o modelo real, parte da copy saía igual em condados diferentes, porque o modelo não recebia o que cada um tinha de incomum.
3. Os fatos conferidos cobriam os valores, não as conclusões do texto livre do modelo.

## Decisão

- **Vertical:** troca de telhado, em que o dado de clima se liga diretamente ao anúncio. Venda de imóvel sai do produto.
- **Conta:** quem anuncia digita os próprios números, incluindo o custo por clique copiado do Keyword Planner. Três cenários de conversão por condado; condado que não fecha nem no melhor caso não recebe copy, e o servidor garante isso. Sem ranking nem recomendação.
- **Sinais:** um tipo de tempestade só vira ângulo quando o condado tem mais dias dele que 90% dos condados de porte parecido. Os relatos recentes são uma camada à parte, nunca somada nem comparada com o histórico.
- **Copy:** uma chamada de modelo por ângulo, com um fato escrito pelo código; um controle que só conhece condado e vertical; um título e perguntas de qualificação. O código recusa por regras de texto, pede uma reescrita e lista o resto para uma pessoa.
- **Honestidade:** hipótese, ressalva, "nunca afirme" e forma de teste são texto curado, não saída do modelo. A tela diz que só o tráfego mostra qual ângulo vence.
- **Removidos:** SMS, e-mails e as regras de TCPA; os gatilhos interpretados pelo modelo e o verificador numérico desses fatos (agora só o código escreve fatos); as rotas de comparação de campanhas e de streaming.

## Alternativas descartadas

| Alternativa | Por que não |
|---|---|
| Continuar estimando custo por clique e conversão | Sem fonte confiável; o veredito pareceria mais certo do que é |
| Buscar o custo por clique na API do Google Ads na demo pública | Repassar dados da API por um proxy público tem regra ambígua; copiar do Keyword Planner basta |
| Deixar o modelo escolher o ângulo | A escolha é uma comparação de contagens, que o código faz com exatidão |
| Dar nota ou ordenar os condados | Um número único misturaria conta, histórico e relatos recentes |
| Julgar a copy com um segundo modelo antes de mostrar | Custo e demora por pedido; regras determinísticas mais revisão humana são auditáveis |

## Consequências

- Positivo: todo número da tela vem do usuário ou de uma fonte nomeada; os condados recebem ângulos diferentes.
- Negativo: o usuário precisa trazer números; as regras de texto são por padrão e pedem manutenção; os ângulos são hipótese até serem testados com tráfego.
- A correção numérica de fatos do modelo, que a primeira versão mostrava, deixa de existir porque o modelo não afirma fatos.
