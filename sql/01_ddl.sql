-- ============================================================================
-- Projeto: Data Warehouse Olist E-Commerce (Esquema Estrela / Star Schema)
-- Banco de Dados: PostgreSQL 16 (dw_olist)
-- Arquivo: sql/01_ddl.sql
-- Descrição: Criação das tabelas Dimensão e da Tabela Fato (fato_vendas)
--            com chaves substitutas (Surrogate Keys), integridade referencial
--            e índices otimizados para consultas analíticas (OLAP).
-- ============================================================================

-- Remoção segura na ordem inversa de dependência (Idempotência)
DROP TABLE IF EXISTS fato_vendas CASCADE;
DROP TABLE IF EXISTS dim_pagamento CASCADE;
DROP TABLE IF EXISTS dim_vendedor CASCADE;
DROP TABLE IF EXISTS dim_produto CASCADE;
DROP TABLE IF EXISTS dim_cliente CASCADE;
DROP TABLE IF EXISTS dim_tempo CASCADE;

-- ============================================================================
-- 1. DIMENSÕES
-- ============================================================================

-- 1.1 Dimensão Tempo (Role-Playing Dimension: compra e entrega)
-- Nota: sk_tempo usa formato inteiro YYYYMMDD para datas reais e -1 para "Não Entregue".
CREATE TABLE dim_tempo (
    sk_tempo            INT             PRIMARY KEY,
    data_completa       DATE            UNIQUE,
    ano                 INT,
    trimestre           INT             CHECK (trimestre IS NULL OR trimestre BETWEEN 1 AND 4),
    mes                 INT             CHECK (mes IS NULL OR mes BETWEEN 1 AND 12),
    nome_mes            VARCHAR(20)     NOT NULL,
    dia_semana          VARCHAR(20)     NOT NULL,
    flag_fim_de_semana  BOOLEAN         NOT NULL DEFAULT FALSE
);

COMMENT ON TABLE dim_tempo IS 'Dimensão calendário utilizada como Role-Playing Dimension (data de compra e data de entrega).';
COMMENT ON COLUMN dim_tempo.sk_tempo IS 'Chave substituta no formato YYYYMMDD ou -1 para pedidos ainda não entregues.';

-- 1.2 Dimensão Cliente
CREATE TABLE dim_cliente (
    sk_cliente          INT             PRIMARY KEY,
    customer_unique_id  VARCHAR(50)     NOT NULL UNIQUE,
    cidade              VARCHAR(100)    NOT NULL,
    estado              VARCHAR(2)      NOT NULL,
    regiao              VARCHAR(20)     NOT NULL
);

COMMENT ON TABLE dim_cliente IS 'Dimensão de clientes únicos (customer_unique_id) com localização padronizada e região derivada da UF.';

-- 1.3 Dimensão Produto
CREATE TABLE dim_produto (
    sk_produto          INT             PRIMARY KEY,
    product_id          VARCHAR(50)     NOT NULL UNIQUE,
    categoria           VARCHAR(100)    NOT NULL DEFAULT 'Não Informado',
    peso_g              DECIMAL(10, 2)  CHECK (peso_g IS NULL OR peso_g >= 0),
    comprimento_cm      DECIMAL(10, 2)  CHECK (comprimento_cm IS NULL OR comprimento_cm >= 0),
    altura_cm           DECIMAL(10, 2)  CHECK (altura_cm IS NULL OR altura_cm >= 0),
    largura_cm          DECIMAL(10, 2)  CHECK (largura_cm IS NULL OR largura_cm >= 0)
);

COMMENT ON TABLE dim_produto IS 'Dimensão de produtos do catálogo Olist com atributos físicos e categoria tratada.';

-- 1.4 Dimensão Vendedor
CREATE TABLE dim_vendedor (
    sk_vendedor         INT             PRIMARY KEY,
    seller_id           VARCHAR(50)     NOT NULL UNIQUE,
    cidade              VARCHAR(100)    NOT NULL,
    estado              VARCHAR(2)      NOT NULL,
    regiao              VARCHAR(20)     NOT NULL
);

COMMENT ON TABLE dim_vendedor IS 'Dimensão de vendedores (sellers) com localização padronizada e região derivada da UF.';

-- 1.5 Dimensão Pagamento
CREATE TABLE dim_pagamento (
    sk_tipo_pagamento   INT             PRIMARY KEY,
    tipo_pagamento      VARCHAR(30)     NOT NULL,
    numero_parcelas     INT             NOT NULL CHECK (numero_parcelas >= 0),
    CONSTRAINT uq_dim_pagamento UNIQUE (tipo_pagamento, numero_parcelas)
);

COMMENT ON TABLE dim_pagamento IS 'Dimensão do meio de pagamento principal do pedido combinando modalidade e parcelamento.';

-- ============================================================================
-- 2. TABELA FATO
-- ============================================================================

-- 2.1 Fato Vendas (Grão: 1 linha por item de pedido / order_items)
CREATE TABLE fato_vendas (
    sk_venda            INT             PRIMARY KEY,
    order_id            VARCHAR(50)     NOT NULL,
    sk_tempo_compra     INT             NOT NULL,
    sk_tempo_entrega    INT             NOT NULL,
    sk_cliente          INT             NOT NULL,
    sk_produto          INT             NOT NULL,
    sk_vendedor         INT             NOT NULL,
    sk_tipo_pagamento   INT             NOT NULL,
    preco               DECIMAL(10, 2)  NOT NULL CHECK (preco >= 0),
    valor_frete         DECIMAL(10, 2)  NOT NULL CHECK (valor_frete >= 0),
    valor_total_item    DECIMAL(10, 2)  NOT NULL CHECK (valor_total_item >= 0),
    nota_avaliacao      INT             CHECK (nota_avaliacao IS NULL OR nota_avaliacao BETWEEN 1 AND 5),
    dias_para_entrega   INT,
    dias_atraso         INT,

    CONSTRAINT fk_fato_tempo_compra
        FOREIGN KEY (sk_tempo_compra) REFERENCES dim_tempo (sk_tempo),
    CONSTRAINT fk_fato_tempo_entrega
        FOREIGN KEY (sk_tempo_entrega) REFERENCES dim_tempo (sk_tempo),
    CONSTRAINT fk_fato_cliente
        FOREIGN KEY (sk_cliente) REFERENCES dim_cliente (sk_cliente),
    CONSTRAINT fk_fato_produto
        FOREIGN KEY (sk_produto) REFERENCES dim_produto (sk_produto),
    CONSTRAINT fk_fato_vendedor
        FOREIGN KEY (sk_vendedor) REFERENCES dim_vendedor (sk_vendedor),
    CONSTRAINT fk_fato_tipo_pagamento
        FOREIGN KEY (sk_tipo_pagamento) REFERENCES dim_pagamento (sk_tipo_pagamento)
);

COMMENT ON TABLE fato_vendas IS 'Tabela fato central do DW na granularidade de item de pedido (order_items).';
COMMENT ON COLUMN fato_vendas.order_id IS 'Dimensão degenerada (Degenerate Dimension) identificando o pedido original.';
COMMENT ON COLUMN fato_vendas.valor_total_item IS 'Soma de preco + valor_frete do item.';
COMMENT ON COLUMN fato_vendas.dias_para_entrega IS 'Diferença em dias entre a entrega real ao cliente e a data da compra (NULL se não entregue).';
COMMENT ON COLUMN fato_vendas.dias_atraso IS 'Diferença em dias entre a entrega real e a entrega estimada (> 0 indica atraso; <= 0 no prazo/adiantado; NULL se não entregue).';

-- ============================================================================
-- 3. REGISTROS SENTINELA PADRÃO (INTEGRIDADE REFERENCIAL)
-- ============================================================================

INSERT INTO dim_tempo (
    sk_tempo, data_completa, ano, trimestre, mes, nome_mes, dia_semana, flag_fim_de_semana
) VALUES (
    -1, NULL, NULL, NULL, NULL, 'Não Entregue', 'Não Entregue', FALSE
) ON CONFLICT (sk_tempo) DO NOTHING;

INSERT INTO dim_pagamento (
    sk_tipo_pagamento, tipo_pagamento, numero_parcelas
) VALUES (
    -1, 'Não Informado', 0
) ON CONFLICT (sk_tipo_pagamento) DO NOTHING;

-- ============================================================================
-- 4. ÍNDICES PARA PERFORMANCE OLAP (CHAVES ESTRANGEIRAS E FILTROS COMUNS)
-- ============================================================================

-- Índices nas FKs e Dimensão Degenerada da Fato
CREATE INDEX idx_fato_vendas_tempo_compra   ON fato_vendas (sk_tempo_compra);
CREATE INDEX idx_fato_vendas_tempo_entrega  ON fato_vendas (sk_tempo_entrega);
CREATE INDEX idx_fato_vendas_cliente        ON fato_vendas (sk_cliente);
CREATE INDEX idx_fato_vendas_produto        ON fato_vendas (sk_produto);
CREATE INDEX idx_fato_vendas_vendedor       ON fato_vendas (sk_vendedor);
CREATE INDEX idx_fato_vendas_tipo_pagamento ON fato_vendas (sk_tipo_pagamento);
CREATE INDEX idx_fato_vendas_order_id       ON fato_vendas (order_id);

-- Índices de agrupamento analítico frequente nas Dimensões
CREATE INDEX idx_dim_tempo_ano_trimestre    ON dim_tempo (ano, trimestre, mes);
CREATE INDEX idx_dim_cliente_regiao_uf      ON dim_cliente (regiao, estado);
CREATE INDEX idx_dim_vendedor_regiao_uf     ON dim_vendedor (regiao, estado);
CREATE INDEX idx_dim_produto_categoria      ON dim_produto (categoria);
