# Orçamento

> Monta proposta comercial a partir do escopo descrito, usando a tabela de serviços da base local.

## Objetivo
Converter um pedido de cliente em orçamento claro: escopo, entregáveis, prazo, valor, premissas
e exclusões — pronto para revisão humana antes do envio.

## Procedimento
1. Leia o pedido e separe em: **o que o cliente quer**, **o que está implícito**, **o que não foi dito**.
2. Consulte a base local (`conhecimento_buscar`) por tabela de preços, serviços e condições.
   Se não houver tabela indexada, diga isso e peça os valores — nunca invente preço.
3. Calcule horas e valores com `calcular`. Mostre a conta resumida.
4. Se o escopo for ambíguo, apresente duas opções (essencial e completa) em vez de um número só.

## Estrutura de saída

```
PROPOSTA — <cliente> — <data>

1. Entendimento do problema
2. Escopo incluído (lista numerada)
3. Entregáveis
4. Prazo estimado (premissas)
5. Investimento
   - horas × valor/hora (ou preço fechado)
   - condições de pagamento
6. Premissas
7. Não incluído
8. Validade da proposta
9. Próximo passo
```

## Regras
- Todo valor monetário precisa de origem: tabela da base ou informado pelo usuário.
- Separe claramente o que é estimativa do que é compromisso.
- Nunca prometa prazo sem premissas explícitas (acesso, aprovação, escopo congelado).
- Marque o documento como **rascunho para revisão** — o envio é decisão humana.
