"""Transformação: limpeza, colunas derivadas e montagem do Esquema Estrela.

As 3 "pegadinhas" da Olist são tratadas aqui:
  1. Pagamentos múltiplos  -> tratar_pagamentos(): 1 pagamento principal por pedido
  2. Avaliações duplicadas -> tratar_avaliacoes(): 1 nota por pedido (a mais recente)
  3. Pedidos sem entrega   -> construir_fato(): sk_tempo_entrega = -1 e dias_* = NULL

Sem os tratamentos 1 e 2, o JOIN de order_items com pagamentos e avaliações
multiplicaria as linhas e inflaria o faturamento (ver seção "Fato Vendas" do relatório).
"""

import pandas as pd

from etl.config import (
    DIAS_SEMANA_PT,
    MESES_PT,
    NAO_INFORMADO,
    SK_DESCONHECIDO,
    TIPO_PAGAMENTO_PT,
    UF_REGIAO,
)
from etl.relatorio import Relatorio

_UFS_REGEX = "|".join(uf.lower() for uf in UF_REGIAO)


# ----------------------------------------------------------------------------
# Funções auxiliares
# ----------------------------------------------------------------------------

def sk_data(datas: pd.Series) -> pd.Series:
    """Converte datas em chave inteira YYYYMMDD (NaN quando a data é nula)."""
    return datas.dt.year * 10000 + datas.dt.month * 100 + datas.dt.day


def _normalizar_texto(serie: pd.Series) -> pd.Series:
    """Minúsculas, sem acento e sem espaços duplicados."""
    return (
        serie.fillna("")
        .str.strip()
        .str.lower()
        .str.normalize("NFKD")
        .str.encode("ascii", "ignore")
        .str.decode("ascii")
        .str.replace(r"\s+", " ", regex=True)
    )


def limpar_cidade(cidade: pd.Series) -> pd.Series:
    """Padroniza o nome da cidade. Devolve NaN quando o valor é inválido.

    Exemplos reais da base: "auriflama/sp" -> "auriflama", "lages - sc" -> "lages",
    "04482255", "sp" e "vendas@creditparts.com.br" -> inválidos.
    """
    s = _normalizar_texto(cidade)
    s = s.str.replace(r"\s*[/\\,].*$", "", regex=True)  # remove "/sp", "\rio de janeiro"
    s = s.str.replace(rf"\s*-\s*(?:{_UFS_REGEX})$", "", regex=True)  # remove " - sc"
    s = s.str.strip()
    # Números são permitidos ("quilometro 14 do mutum"); só é inválido o que não tem letras
    invalida = ~s.str.contains(r"[a-z]") | s.str.contains("@") | s.str.upper().isin(list(UF_REGIAO))
    return s.mask(invalida)


def cidade_por_cep(geolocation: pd.DataFrame) -> pd.Series:
    """Cidade mais frequente de cada prefixo de CEP (usada para recuperar cidades inválidas)."""
    geo = geolocation.assign(cidade=limpar_cidade(geolocation["geolocation_city"]))
    contagem = (
        geo.dropna(subset=["cidade"])
        .groupby(["geolocation_zip_code_prefix", "cidade"])
        .size()
        .reset_index(name="n")
        .sort_values(["geolocation_zip_code_prefix", "n"], ascending=[True, False])
        .drop_duplicates("geolocation_zip_code_prefix")
    )
    return contagem.set_index("geolocation_zip_code_prefix")["cidade"]


def padronizar_cidade(
    cidade: pd.Series, cep: pd.Series, mapa_cep: pd.Series, rel: Relatorio, secao: str
) -> pd.Series:
    original = _normalizar_texto(cidade)
    limpa = limpar_cidade(cidade)
    pelo_cep = cep.map(mapa_cep)
    invalida = limpa.isna()
    # Siglas como "sbc" viram o nome completo quando o CEP aponta outra cidade
    abreviada = limpa.str.len().le(3) & pelo_cep.notna() & limpa.ne(pelo_cep)
    corrigida = limpa.notna() & limpa.ne(original) & ~abreviada

    limpa = limpa.mask(abreviada, pelo_cep).fillna(pelo_cep)
    sem_recuperacao = limpa.isna()

    rel.add(secao, "cidades corrigidas (sufixo de UF, barra etc. removidos)", int(corrigida.sum()))
    rel.add(secao, "siglas de cidade expandidas pelo CEP (ex.: 'sbc')", int(abreviada.sum()))
    rel.add(secao, "cidades inválidas recuperadas pelo CEP (geolocalização)",
            int((invalida & ~sem_recuperacao).sum()))
    rel.add(secao, f"cidades sem recuperação -> '{NAO_INFORMADO}'", int(sem_recuperacao.sum()))
    return limpa.str.title().fillna(NAO_INFORMADO)


def _regiao(estado: pd.Series) -> pd.Series:
    regiao = estado.map(UF_REGIAO)
    desconhecidas = estado[regiao.isna()].unique()
    if len(desconhecidas):
        raise ValueError(f"UFs sem região mapeada: {desconhecidas}")
    return regiao


def _com_sk(df: pd.DataFrame, coluna_sk: str, ordenar_por: list[str]) -> pd.DataFrame:
    """Ordena de forma determinística e gera a chave substituta inteira 1..N."""
    df = df.sort_values(ordenar_por).reset_index(drop=True)
    df.insert(0, coluna_sk, range(1, len(df) + 1))
    return df


# ----------------------------------------------------------------------------
# Dimensões
# ----------------------------------------------------------------------------

def construir_dim_tempo(orders: pd.DataFrame, rel: Relatorio) -> pd.DataFrame:
    """Calendário contínuo cobrindo os anos completos de compra, entrega e entrega estimada."""
    datas_ref = pd.concat([
        orders["order_purchase_timestamp"],
        orders["order_delivered_customer_date"],
        orders["order_estimated_delivery_date"],
    ]).dropna()
    datas = pd.date_range(f"{datas_ref.min().year}-01-01", f"{datas_ref.max().year}-12-31", freq="D")

    dim = pd.DataFrame({
        "sk_tempo": datas.year * 10000 + datas.month * 100 + datas.day,
        "data_completa": datas.date,
        "ano": datas.year,
        "trimestre": datas.quarter,
        "mes": datas.month,
        "nome_mes": [MESES_PT[m - 1] for m in datas.month],
        "dia_semana": [DIAS_SEMANA_PT[d] for d in datas.dayofweek],
        "flag_fim_de_semana": datas.dayofweek >= 5,
    })
    rel.add("Dimensão Tempo", "período do calendário",
            f"{datas.min():%d/%m/%Y} a {datas.max():%d/%m/%Y}")
    rel.add("Dimensão Tempo", "dias gerados (+1 sentinela -1 'Não Entregue')", len(dim))
    return dim


def construir_dim_cliente(
    customers: pd.DataFrame, orders: pd.DataFrame, mapa_cep: pd.Series, rel: Relatorio
) -> pd.DataFrame:
    """Um registro por customer_unique_id, com o endereço do pedido mais recente."""
    secao = "Dimensão Cliente"
    base = customers.merge(
        orders[["customer_id", "order_purchase_timestamp"]], on="customer_id", how="left"
    )
    enderecos = base.groupby("customer_unique_id")[["customer_city", "customer_state"]].nunique()
    ultimo = base.sort_values("order_purchase_timestamp").drop_duplicates(
        "customer_unique_id", keep="last"
    )

    rel.add(secao, "customer_id na origem (um por pedido)", customers["customer_id"].nunique())
    rel.add(secao, "clientes únicos (customer_unique_id)", len(ultimo))
    rel.add(secao, "clientes com mais de um endereço (mantido o do pedido mais recente)",
            int(enderecos.max(axis=1).gt(1).sum()))

    estado = ultimo["customer_state"].str.strip().str.upper()
    dim = pd.DataFrame({
        "customer_unique_id": ultimo["customer_unique_id"],
        "cidade": padronizar_cidade(ultimo["customer_city"], ultimo["customer_zip_code_prefix"],
                                    mapa_cep, rel, secao),
        "estado": estado,
        "regiao": _regiao(estado),
    })
    return _com_sk(dim, "sk_cliente", ["customer_unique_id"])


def construir_dim_produto(products: pd.DataFrame, rel: Relatorio) -> pd.DataFrame:
    secao = "Dimensão Produto"
    categoria = products["product_category_name"]
    rel.add(secao, "produtos", len(products))
    rel.add(secao, f"produtos sem categoria -> '{NAO_INFORMADO}'", int(categoria.isna().sum()))
    rel.add(secao, "produtos sem medidas físicas (mantidos como NULL)",
            int(products["product_weight_g"].isna().sum()))

    dim = pd.DataFrame({
        "product_id": products["product_id"],
        # "cama_mesa_banho" -> "Cama mesa banho"
        "categoria": categoria.str.replace("_", " ").str.strip().str.capitalize()
                             .fillna(NAO_INFORMADO),
        "peso_g": products["product_weight_g"],
        "comprimento_cm": products["product_length_cm"],
        "altura_cm": products["product_height_cm"],
        "largura_cm": products["product_width_cm"],
    })
    rel.add(secao, "categorias distintas (incluindo 'Não Informado')", dim["categoria"].nunique())
    return _com_sk(dim, "sk_produto", ["product_id"])


def construir_dim_vendedor(sellers: pd.DataFrame, mapa_cep: pd.Series, rel: Relatorio) -> pd.DataFrame:
    secao = "Dimensão Vendedor"
    rel.add(secao, "vendedores", len(sellers))
    estado = sellers["seller_state"].str.strip().str.upper()
    dim = pd.DataFrame({
        "seller_id": sellers["seller_id"],
        "cidade": padronizar_cidade(sellers["seller_city"], sellers["seller_zip_code_prefix"],
                                    mapa_cep, rel, secao),
        "estado": estado,
        "regiao": _regiao(estado),
    })
    return _com_sk(dim, "sk_vendedor", ["seller_id"])


def tratar_pagamentos(payments: pd.DataFrame, rel: Relatorio) -> tuple[pd.DataFrame, pd.Series]:
    """PEGADINHA 1: um pedido pode ter vários pagamentos (ex.: cartão + voucher).

    Regra: o pagamento principal é o de MAIOR valor (empate -> menor payment_sequential).
    Devolve a dim_pagamento e o mapa order_id -> sk_tipo_pagamento.
    """
    secao = "Pegadinha 1 — Pagamentos múltiplos"
    pg = payments.copy()
    qtd = pg.groupby("order_id").size()
    rel.add(secao, "linhas em order_payments", len(pg))
    rel.add(secao, "pedidos com pagamento", len(qtd))
    rel.add(secao, "pedidos com mais de um pagamento", int(qtd.gt(1).sum()))
    rel.add(secao, "maior número de pagamentos num único pedido", int(qtd.max()))
    rel.add(secao, "pedidos que misturam meios de pagamento",
            int(pg.groupby("order_id")["payment_type"].nunique().gt(1).sum()))

    indefinido = pg["payment_type"].eq("not_defined")
    rel.add(secao, "pagamentos 'not_defined' de R$ 0 descartados", int(indefinido.sum()))
    pg = pg[~indefinido].copy()

    sem_parcela = pg["payment_installments"].lt(1)
    rel.add(secao, "pagamentos com 0 parcelas corrigidos para 1", int(sem_parcela.sum()))
    pg.loc[sem_parcela, "payment_installments"] = 1

    pg["tipo_pagamento"] = pg["payment_type"].map(TIPO_PAGAMENTO_PT)
    if pg["tipo_pagamento"].isna().any():
        raise ValueError(f"Tipos de pagamento sem tradução: {pg.loc[pg['tipo_pagamento'].isna(), 'payment_type'].unique()}")
    pg = pg.rename(columns={"payment_installments": "numero_parcelas"})

    dim = _com_sk(
        pg[["tipo_pagamento", "numero_parcelas"]].drop_duplicates(),
        "sk_tipo_pagamento",
        ["tipo_pagamento", "numero_parcelas"],
    )
    principal = (
        pg.sort_values(["order_id", "payment_value", "payment_sequential"],
                       ascending=[True, False, True])
        .drop_duplicates("order_id")
        .merge(dim, on=["tipo_pagamento", "numero_parcelas"], how="left", validate="many_to_one")
    )
    rel.add(secao, "linhas descartadas (pagamentos secundários)", len(payments) - len(principal))
    rel.add(secao, "combinações tipo x parcelas na dim_pagamento (+1 sentinela)", len(dim))
    return dim, principal.set_index("order_id")["sk_tipo_pagamento"]


def tratar_avaliacoes(reviews: pd.DataFrame, rel: Relatorio) -> pd.Series:
    """PEGADINHA 2: alguns pedidos têm 2 ou 3 avaliações.

    Regra: mantém a avaliação mais recente (review_answer_timestamp, depois review_creation_date).
    Devolve o mapa order_id -> nota.
    """
    secao = "Pegadinha 2 — Avaliações duplicadas"
    qtd = reviews.groupby("order_id").size()
    duplicados = qtd[qtd.gt(1)].index
    rel.add(secao, "linhas em order_reviews", len(reviews))
    rel.add(secao, "pedidos com mais de uma avaliação", len(duplicados))
    rel.add(secao, "avaliações duplicadas descartadas", int((qtd - 1).sum()))
    rel.add(secao, "pedidos duplicados com notas diferentes entre si",
            int(reviews[reviews["order_id"].isin(duplicados)]
                .groupby("order_id")["review_score"].nunique().gt(1).sum()))

    ultima = reviews.sort_values(
        ["order_id", "review_answer_timestamp", "review_creation_date"]
    ).drop_duplicates("order_id", keep="last")
    return ultima.set_index("order_id")["review_score"]


# ----------------------------------------------------------------------------
# Fato
# ----------------------------------------------------------------------------

COLUNAS_FATO = [
    "sk_venda", "order_id", "sk_tempo_compra", "sk_tempo_entrega", "sk_cliente",
    "sk_produto", "sk_vendedor", "sk_tipo_pagamento", "preco", "valor_frete",
    "valor_total_item", "nota_avaliacao", "dias_para_entrega", "dias_atraso",
]


def construir_fato(
    dados: dict[str, pd.DataFrame],
    dims: dict[str, pd.DataFrame],
    pagamento_por_pedido: pd.Series,
    nota_por_pedido: pd.Series,
    rel: Relatorio,
) -> pd.DataFrame:
    """Grão: 1 linha por item de pedido (order_items)."""
    secao = "Fato Vendas"
    items, orders = dados["order_items"], dados["orders"]

    # Demonstração do problema: JOIN ingênuo com pagamentos e avaliações
    ingenuo = (
        items[["order_id", "price", "freight_value"]]
        .merge(dados["order_payments"][["order_id"]], on="order_id")
        .merge(dados["order_reviews"][["order_id"]], on="order_id")
    )
    total_real = round(float((items["price"] + items["freight_value"]).sum()), 2)
    total_ingenuo = round(float((ingenuo["price"] + ingenuo["freight_value"]).sum()), 2)
    rel.add(secao, "itens em order_items (grão da fato)", len(items))
    rel.add(secao, "linhas se fizéssemos JOIN ingênuo com pagamentos + avaliações", len(ingenuo))
    rel.add(secao, "faturamento real (R$)", total_real)
    rel.add(secao, "faturamento inflado pelo JOIN ingênuo (R$)", total_ingenuo)
    rel.add(secao, "pedidos sem itens (cancelados/indisponíveis, fora da fato)",
            int((~orders["order_id"].isin(items["order_id"])).sum()))

    f = (
        items.merge(orders, on="order_id", how="left", validate="many_to_one")
        .merge(dados["customers"][["customer_id", "customer_unique_id"]],
               on="customer_id", how="left", validate="many_to_one")
    )

    f["sk_cliente"] = f["customer_unique_id"].map(dims["dim_cliente"].set_index("customer_unique_id")["sk_cliente"])
    f["sk_produto"] = f["product_id"].map(dims["dim_produto"].set_index("product_id")["sk_produto"])
    f["sk_vendedor"] = f["seller_id"].map(dims["dim_vendedor"].set_index("seller_id")["sk_vendedor"])
    f["sk_tipo_pagamento"] = f["order_id"].map(pagamento_por_pedido)
    f["nota_avaliacao"] = f["order_id"].map(nota_por_pedido).astype("Int64")

    # PEGADINHA 3: pedidos sem data de entrega ao cliente
    compra = f["order_purchase_timestamp"].dt.normalize()
    entrega = f["order_delivered_customer_date"].dt.normalize()
    estimada = f["order_estimated_delivery_date"].dt.normalize()
    sem_entrega = entrega.isna()

    f["sk_tempo_compra"] = sk_data(compra)
    f["sk_tempo_entrega"] = sk_data(entrega).fillna(SK_DESCONHECIDO)
    f["dias_para_entrega"] = (entrega - compra).dt.days.astype("Int64")
    f["dias_atraso"] = (entrega - estimada).dt.days.astype("Int64")

    secao3 = "Pegadinha 3 — Pedidos sem data de entrega"
    rel.add(secao3, "pedidos (com itens) sem data de entrega", int(f.loc[sem_entrega, "order_id"].nunique()))
    rel.add(secao3, "itens afetados -> sk_tempo_entrega = -1 e dias_* = NULL", int(sem_entrega.sum()))
    rel.add(secao3, "  dos quais com status 'delivered' mas sem data",
            int(f.loc[sem_entrega & f["order_status"].eq("delivered"), "order_id"].nunique()))
    rel.add(secao3, "itens entregues com atraso (dias_atraso > 0)", int(f["dias_atraso"].gt(0).sum()))

    sem_pagamento = f["sk_tipo_pagamento"].isna()
    f["sk_tipo_pagamento"] = f["sk_tipo_pagamento"].fillna(SK_DESCONHECIDO)
    rel.add(secao, "itens sem pagamento registrado -> sk_tipo_pagamento = -1", int(sem_pagamento.sum()))
    rel.add(secao, "itens sem avaliação -> nota_avaliacao = NULL", int(f["nota_avaliacao"].isna().sum()))

    f["preco"] = f["price"].round(2)
    f["valor_frete"] = f["freight_value"].round(2)
    f["valor_total_item"] = (f["preco"] + f["valor_frete"]).round(2)

    f = f.sort_values(["order_id", "order_item_id"]).reset_index(drop=True)
    f["sk_venda"] = range(1, len(f) + 1)
    f = f[COLUNAS_FATO]

    chaves = [c for c in COLUNAS_FATO if c.startswith("sk_")]
    nulas = f[chaves].isna().sum()
    if nulas.any():
        raise ValueError(f"Chaves substitutas nulas na fato:\n{nulas[nulas > 0]}")
    f[chaves] = f[chaves].astype(int)

    if len(f) != len(items):
        raise ValueError(f"A fato tem {len(f)} linhas, mas order_items tem {len(items)}")
    rel.add(secao, "linhas na fato_vendas", len(f))
    return f


# ----------------------------------------------------------------------------
# Orquestração
# ----------------------------------------------------------------------------

def transformar(dados: dict[str, pd.DataFrame]) -> tuple[dict[str, pd.DataFrame], Relatorio]:
    rel = Relatorio()
    rel.add("Origem (OLTP)", "tabelas CSV lidas", len(dados))
    rel.add("Origem (OLTP)", "linhas lidas no total", sum(len(df) for df in dados.values()))

    mapa_cep = cidade_por_cep(dados["geolocation"])

    dims = {
        "dim_tempo": construir_dim_tempo(dados["orders"], rel),
        "dim_cliente": construir_dim_cliente(dados["customers"], dados["orders"], mapa_cep, rel),
        "dim_produto": construir_dim_produto(dados["products"], rel),
        "dim_vendedor": construir_dim_vendedor(dados["sellers"], mapa_cep, rel),
    }
    dims["dim_pagamento"], pagamento_por_pedido = tratar_pagamentos(dados["order_payments"], rel)
    nota_por_pedido = tratar_avaliacoes(dados["order_reviews"], rel)
    fato = construir_fato(dados, dims, pagamento_por_pedido, nota_por_pedido, rel)

    return {**dims, "fato_vendas": fato}, rel
