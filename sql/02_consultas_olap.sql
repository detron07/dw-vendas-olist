-- ============================================================================
-- Projeto: Data Warehouse Olist E-Commerce
-- Arquivo: sql/02_consultas_olap.sql
-- Descrição: Consultas analíticas (OLAP) sobre o Esquema Estrela.
--
-- Observações sobre o grão:
--   * fato_vendas tem 1 linha por ITEM de pedido. Métricas de pedido (entrega,
--     atraso, nota, pagamento) se repetem em todos os itens do mesmo pedido.
--     Por isso, nas análises por pedido usamos o CTE "pedidos", que leva o
--     dado ao grão de 1 linha por order_id antes de agregar.
--   * Os dados vão de set/2016 a out/2018; 2016 e set-out/2018 têm pouco volume.
-- ============================================================================


-- ----------------------------------------------------------------------------
-- Q1. Faturamento por região do cliente e trimestre (com subtotais via ROLLUP)
-- Pergunta: quais regiões mais faturam e como isso evolui ao longo do tempo?
-- ----------------------------------------------------------------------------
SELECT
    CASE WHEN GROUPING(c.regiao) = 1 THEN '** Total geral' ELSE c.regiao END        AS regiao,
    CASE WHEN GROUPING(t.ano) = 1 THEN '** Todos'
         ELSE t.ano || '-T' || t.trimestre END                                       AS periodo,
    COUNT(DISTINCT f.order_id)                                                       AS pedidos,
    SUM(f.valor_total_item)                                                          AS faturamento,
    ROUND(SUM(f.valor_total_item) / COUNT(DISTINCT f.order_id), 2)                   AS ticket_medio
FROM fato_vendas f
JOIN dim_cliente c ON c.sk_cliente = f.sk_cliente
JOIN dim_tempo   t ON t.sk_tempo   = f.sk_tempo_compra
GROUP BY ROLLUP (c.regiao, (t.ano, t.trimestre))
ORDER BY GROUPING(c.regiao), c.regiao, GROUPING(t.ano), t.ano, t.trimestre;


-- ----------------------------------------------------------------------------
-- Q2. Taxa de atraso e prazo médio de entrega por estado do cliente
-- Pergunta: em quais UFs a Olist mais atrasa? (apenas pedidos entregues)
-- ----------------------------------------------------------------------------
WITH pedidos AS (
    SELECT DISTINCT order_id, sk_cliente, dias_para_entrega, dias_atraso
    FROM fato_vendas
    WHERE sk_tempo_entrega <> -1
)
SELECT
    c.estado,
    c.regiao,
    COUNT(*)                                                                         AS pedidos_entregues,
    COUNT(*) FILTER (WHERE p.dias_atraso > 0)                                        AS pedidos_atrasados,
    ROUND(100.0 * COUNT(*) FILTER (WHERE p.dias_atraso > 0) / COUNT(*), 1)           AS taxa_atraso_pct,
    ROUND(AVG(p.dias_para_entrega), 1)                                               AS prazo_medio_dias,
    RANK() OVER (ORDER BY 1.0 * COUNT(*) FILTER (WHERE p.dias_atraso > 0) / COUNT(*) DESC) AS ranking_atraso
FROM pedidos p
JOIN dim_cliente c ON c.sk_cliente = p.sk_cliente
GROUP BY c.estado, c.regiao
ORDER BY ranking_atraso;


-- ----------------------------------------------------------------------------
-- Q3. Categorias com pior avaliação (mínimo de 300 itens avaliados)
-- Pergunta: quais categorias geram clientes mais insatisfeitos?
-- ----------------------------------------------------------------------------
SELECT
    p.categoria,
    COUNT(f.nota_avaliacao)                                                          AS itens_avaliados,
    ROUND(AVG(f.nota_avaliacao), 2)                                                  AS nota_media,
    ROUND(100.0 * COUNT(*) FILTER (WHERE f.nota_avaliacao <= 2)
                / COUNT(f.nota_avaliacao), 1)                                        AS pct_notas_1_e_2,
    ROUND(100.0 * COUNT(*) FILTER (WHERE f.dias_atraso > 0)
                / NULLIF(COUNT(f.dias_atraso), 0), 1)                                AS taxa_atraso_pct
FROM fato_vendas f
JOIN dim_produto p ON p.sk_produto = f.sk_produto
GROUP BY p.categoria
HAVING COUNT(f.nota_avaliacao) >= 300
ORDER BY nota_media ASC
LIMIT 10;


-- ----------------------------------------------------------------------------
-- Q4. Meios de pagamento: participação no faturamento, ticket e parcelamento
-- Pergunta: como o cliente paga e qual meio traz pedidos de maior valor?
-- ----------------------------------------------------------------------------
WITH pedidos AS (
    SELECT order_id, sk_tipo_pagamento, SUM(valor_total_item) AS valor_pedido
    FROM fato_vendas
    GROUP BY order_id, sk_tipo_pagamento
)
SELECT
    d.tipo_pagamento,
    COUNT(*)                                                                         AS pedidos,
    SUM(p.valor_pedido)                                                              AS faturamento,
    ROUND(100.0 * SUM(p.valor_pedido) / SUM(SUM(p.valor_pedido)) OVER (), 1)         AS participacao_pct,
    ROUND(AVG(p.valor_pedido), 2)                                                    AS ticket_medio,
    ROUND(AVG(d.numero_parcelas), 1)                                                 AS parcelas_media,
    ROUND(100.0 * COUNT(*) FILTER (WHERE d.numero_parcelas >= 6) / COUNT(*), 1)      AS pct_6x_ou_mais
FROM pedidos p
JOIN dim_pagamento d ON d.sk_tipo_pagamento = p.sk_tipo_pagamento
GROUP BY d.tipo_pagamento
ORDER BY faturamento DESC;


-- ----------------------------------------------------------------------------
-- Q5. Evolução mensal: faturamento, crescimento mês a mês e acumulado no ano
-- Pergunta: a operação está crescendo? Há sazonalidade (ex.: Black Friday)?
-- Período: jan/2017 a ago/2018 (meses completos; 2016 e set/2018 têm só
-- poucos pedidos e distorceriam o crescimento mês a mês)
-- ----------------------------------------------------------------------------
WITH mensal AS (
    SELECT
        t.ano,
        t.mes,
        t.nome_mes,
        COUNT(DISTINCT f.order_id)  AS pedidos,
        SUM(f.valor_total_item)     AS faturamento
    FROM fato_vendas f
    JOIN dim_tempo t ON t.sk_tempo = f.sk_tempo_compra
    WHERE f.sk_tempo_compra BETWEEN 20170101 AND 20180831
    GROUP BY t.ano, t.mes, t.nome_mes
)
SELECT
    ano,
    mes,
    nome_mes,
    pedidos,
    faturamento,
    ROUND(faturamento / pedidos, 2)                                                  AS ticket_medio,
    ROUND(100.0 * (faturamento - LAG(faturamento) OVER w) / LAG(faturamento) OVER w, 1) AS crescimento_mom_pct,
    SUM(faturamento) OVER (PARTITION BY ano ORDER BY mes)                            AS acumulado_ano
FROM mensal
WINDOW w AS (ORDER BY ano, mes)
ORDER BY ano, mes;


-- ----------------------------------------------------------------------------
-- Q6. Impacto do atraso na satisfação do cliente
-- Pergunta: quanto a nota cai quando a entrega atrasa?
-- ----------------------------------------------------------------------------
WITH pedidos AS (
    SELECT DISTINCT order_id, dias_atraso, nota_avaliacao, sk_tempo_entrega
    FROM fato_vendas
    WHERE nota_avaliacao IS NOT NULL
),
faixas AS (
    SELECT
        nota_avaliacao,
        CASE
            WHEN sk_tempo_entrega = -1 THEN '7. Não entregue'
            WHEN dias_atraso <= -14    THEN '1. Adiantado 14+ dias'
            WHEN dias_atraso <= -7     THEN '2. Adiantado 7-13 dias'
            WHEN dias_atraso <= 0      THEN '3. No prazo (até 6 dias antes)'
            WHEN dias_atraso <= 7      THEN '4. Atraso de 1-7 dias'
            WHEN dias_atraso <= 14     THEN '5. Atraso de 8-14 dias'
            ELSE                            '6. Atraso de 15+ dias'
        END AS faixa_entrega
    FROM pedidos
)
SELECT
    faixa_entrega,
    COUNT(*)                                                                         AS pedidos,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)                               AS pct_pedidos,
    ROUND(AVG(nota_avaliacao), 2)                                                    AS nota_media,
    ROUND(100.0 * COUNT(*) FILTER (WHERE nota_avaliacao = 1) / COUNT(*), 1)          AS pct_nota_1,
    ROUND(100.0 * COUNT(*) FILTER (WHERE nota_avaliacao = 5) / COUNT(*), 1)          AS pct_nota_5
FROM faixas
GROUP BY faixa_entrega
ORDER BY faixa_entrega;


-- ----------------------------------------------------------------------------
-- Q7. Top 10 vendedores por faturamento, com qualidade de serviço
-- Pergunta: quem são os maiores vendedores e eles entregam bem?
-- ----------------------------------------------------------------------------
WITH por_vendedor AS (
    SELECT
        f.sk_vendedor,
        COUNT(DISTINCT f.order_id)                                                   AS pedidos,
        COUNT(*)                                                                     AS itens,
        SUM(f.valor_total_item)                                                      AS faturamento,
        ROUND(AVG(f.nota_avaliacao), 2)                                              AS nota_media,
        ROUND(100.0 * COUNT(*) FILTER (WHERE f.dias_atraso > 0)
                    / NULLIF(COUNT(f.dias_atraso), 0), 1)                            AS taxa_atraso_pct
    FROM fato_vendas f
    GROUP BY f.sk_vendedor
)
SELECT
    RANK() OVER (ORDER BY pv.faturamento DESC)                                       AS ranking,
    LEFT(v.seller_id, 8) || '…'                                                      AS vendedor,
    v.cidade,
    v.estado,
    pv.pedidos,
    pv.faturamento,
    ROUND(100.0 * pv.faturamento / SUM(pv.faturamento) OVER (), 2)                   AS participacao_pct,
    pv.nota_media,
    pv.taxa_atraso_pct
FROM por_vendedor pv
JOIN dim_vendedor v ON v.sk_vendedor = pv.sk_vendedor
ORDER BY ranking
LIMIT 10;


-- ----------------------------------------------------------------------------
-- Q8. Fluxo entre regiões: vendedor -> cliente
-- Pergunta: quanto a distância (região de origem x destino) pesa no frete e no prazo?
-- ----------------------------------------------------------------------------
SELECT
    v.regiao                                                                         AS regiao_vendedor,
    c.regiao                                                                         AS regiao_cliente,
    COUNT(*)                                                                         AS itens,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)                               AS pct_itens,
    ROUND(AVG(f.valor_frete), 2)                                                     AS frete_medio,
    ROUND(100.0 * SUM(f.valor_frete) / SUM(f.valor_total_item), 1)                   AS frete_pct_do_total,
    ROUND(AVG(f.dias_para_entrega), 1)                                               AS prazo_medio_dias,
    ROUND(100.0 * COUNT(*) FILTER (WHERE f.dias_atraso > 0)
                / NULLIF(COUNT(f.dias_atraso), 0), 1)                                AS taxa_atraso_pct
FROM fato_vendas f
JOIN dim_vendedor v ON v.sk_vendedor = f.sk_vendedor
JOIN dim_cliente  c ON c.sk_cliente  = f.sk_cliente
GROUP BY v.regiao, c.regiao
HAVING COUNT(*) >= 100
ORDER BY itens DESC;
