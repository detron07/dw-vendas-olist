# Relatório do ETL — DW Olist

Gerado automaticamente por `python -m etl.main` em 30/11/2026 01:52.

## Origem (OLTP)

| Item | Valor |
|---|---:|
| tabelas CSV lidas | 9 |
| linhas lidas no total | 1.550.922 |

## Dimensão Tempo

| Item | Valor |
|---|---:|
| período do calendário | 01/01/2016 a 31/12/2018 |
| dias gerados (+1 sentinela -1 'Não Entregue') | 1.096 |

## Dimensão Cliente

| Item | Valor |
|---|---:|
| customer_id na origem (um por pedido) | 99.441 |
| clientes únicos (customer_unique_id) | 96.096 |
| clientes com mais de um endereço (mantido o do pedido mais recente) | 122 |
| cidades corrigidas (sufixo de UF, barra etc. removidos) | 0 |
| siglas de cidade expandidas pelo CEP (ex.: 'sbc') | 0 |
| cidades inválidas recuperadas pelo CEP (geolocalização) | 0 |
| cidades sem recuperação -> 'Não Informado' | 0 |

## Dimensão Produto

| Item | Valor |
|---|---:|
| produtos | 32.951 |
| produtos sem categoria -> 'Não Informado' | 610 |
| produtos sem medidas físicas (mantidos como NULL) | 2 |
| categorias distintas (incluindo 'Não Informado') | 74 |

## Dimensão Vendedor

| Item | Valor |
|---|---:|
| vendedores | 3.095 |
| cidades corrigidas (sufixo de UF, barra etc. removidos) | 21 |
| siglas de cidade expandidas pelo CEP (ex.: 'sbc') | 2 |
| cidades inválidas recuperadas pelo CEP (geolocalização) | 7 |
| cidades sem recuperação -> 'Não Informado' | 0 |

## Pegadinha 1 — Pagamentos múltiplos

| Item | Valor |
|---|---:|
| linhas em order_payments | 103.886 |
| pedidos com pagamento | 99.440 |
| pedidos com mais de um pagamento | 2.961 |
| maior número de pagamentos num único pedido | 29 |
| pedidos que misturam meios de pagamento | 2.246 |
| pagamentos 'not_defined' de R$ 0 descartados | 3 |
| pagamentos com 0 parcelas corrigidos para 1 | 2 |
| linhas descartadas (pagamentos secundários) | 4.449 |
| combinações tipo x parcelas na dim_pagamento (+1 sentinela) | 26 |

## Pegadinha 2 — Avaliações duplicadas

| Item | Valor |
|---|---:|
| linhas em order_reviews | 99.224 |
| pedidos com mais de uma avaliação | 547 |
| avaliações duplicadas descartadas | 551 |
| pedidos duplicados com notas diferentes entre si | 202 |

## Fato Vendas

| Item | Valor |
|---|---:|
| itens em order_items (grão da fato) | 112.650 |
| linhas se fizéssemos JOIN ingênuo com pagamentos + avaliações | 117.329 |
| faturamento real (R$) | 15.843.553,24 |
| faturamento inflado pelo JOIN ingênuo (R$) | 16.490.809,55 |
| pedidos sem itens (cancelados/indisponíveis, fora da fato) | 775 |
| itens sem pagamento registrado -> sk_tipo_pagamento = -1 | 3 |
| itens sem avaliação -> nota_avaliacao = NULL | 942 |
| linhas na fato_vendas | 112.650 |

## Pegadinha 3 — Pedidos sem data de entrega

| Item | Valor |
|---|---:|
| pedidos (com itens) sem data de entrega | 2.190 |
| itens afetados -> sk_tempo_entrega = -1 e dias_* = NULL | 2.454 |
|   dos quais com status 'delivered' mas sem data | 8 |
| itens entregues com atraso (dias_atraso > 0) | 7.265 |
