"""Validação da carga: compara números calculados direto dos CSVs com o DW.

Uso: python -m etl.validate   (sai com código 1 se alguma checagem falhar)

Os valores esperados são recalculados aqui de forma independente do transform.py,
para que um erro no ETL não seja "validado" por ele mesmo.
"""

import sys

import pandas as pd
from sqlalchemy import create_engine, text

from etl.config import RAW_DIR, database_url


def _esperado() -> dict[str, float]:
    items = pd.read_csv(RAW_DIR / "olist_order_items_dataset.csv")
    orders = pd.read_csv(RAW_DIR / "olist_orders_dataset.csv",
                         parse_dates=["order_purchase_timestamp", "order_delivered_customer_date"])
    customers = pd.read_csv(RAW_DIR / "olist_customers_dataset.csv")
    products = pd.read_csv(RAW_DIR / "olist_products_dataset.csv")
    sellers = pd.read_csv(RAW_DIR / "olist_sellers_dataset.csv")
    reviews = pd.read_csv(RAW_DIR / "olist_order_reviews_dataset.csv")
    payments = pd.read_csv(RAW_DIR / "olist_order_payments_dataset.csv")

    it = items.merge(orders, on="order_id", how="left")
    ano = it["order_purchase_timestamp"].dt.year
    total = it["price"] + it["freight_value"]
    return {
        "itens na fato": len(items),
        "pedidos distintos na fato": items["order_id"].nunique(),
        "soma de preco (R$)": round(items["price"].sum(), 2),
        "soma de valor_frete (R$)": round(items["freight_value"].sum(), 2),
        "soma de valor_total_item (R$)": round(total.sum(), 2),
        "faturamento 2016 (R$)": round(total[ano == 2016].sum(), 2),
        "faturamento 2017 (R$)": round(total[ano == 2017].sum(), 2),
        "faturamento 2018 (R$)": round(total[ano == 2018].sum(), 2),
        "clientes únicos (dim_cliente)": customers["customer_unique_id"].nunique(),
        "produtos (dim_produto)": len(products),
        "vendedores (dim_vendedor)": len(sellers),
        "itens sem data de entrega (sk = -1)": int(it["order_delivered_customer_date"].isna().sum()),
        "itens sem avaliação (nota NULL)": int((~items["order_id"].isin(reviews["order_id"])).sum()),
        "itens de pedidos sem pagamento válido (sk = -1)": int(
            (~items["order_id"].isin(payments.loc[payments["payment_type"] != "not_defined", "order_id"])).sum()
        ),
    }


CONSULTAS_DW = {
    "itens na fato": "SELECT COUNT(*) FROM fato_vendas",
    "pedidos distintos na fato": "SELECT COUNT(DISTINCT order_id) FROM fato_vendas",
    "soma de preco (R$)": "SELECT SUM(preco) FROM fato_vendas",
    "soma de valor_frete (R$)": "SELECT SUM(valor_frete) FROM fato_vendas",
    "soma de valor_total_item (R$)": "SELECT SUM(valor_total_item) FROM fato_vendas",
    "faturamento 2016 (R$)": "SELECT SUM(f.valor_total_item) FROM fato_vendas f JOIN dim_tempo t ON t.sk_tempo = f.sk_tempo_compra WHERE t.ano = 2016",
    "faturamento 2017 (R$)": "SELECT SUM(f.valor_total_item) FROM fato_vendas f JOIN dim_tempo t ON t.sk_tempo = f.sk_tempo_compra WHERE t.ano = 2017",
    "faturamento 2018 (R$)": "SELECT SUM(f.valor_total_item) FROM fato_vendas f JOIN dim_tempo t ON t.sk_tempo = f.sk_tempo_compra WHERE t.ano = 2018",
    "clientes únicos (dim_cliente)": "SELECT COUNT(*) FROM dim_cliente",
    "produtos (dim_produto)": "SELECT COUNT(*) FROM dim_produto",
    "vendedores (dim_vendedor)": "SELECT COUNT(*) FROM dim_vendedor",
    "itens sem data de entrega (sk = -1)": "SELECT COUNT(*) FROM fato_vendas WHERE sk_tempo_entrega = -1",
    "itens sem avaliação (nota NULL)": "SELECT COUNT(*) FROM fato_vendas WHERE nota_avaliacao IS NULL",
    "itens de pedidos sem pagamento válido (sk = -1)": "SELECT COUNT(*) FROM fato_vendas WHERE sk_tipo_pagamento = -1",
}

# Devem retornar 0 (integridade e consistência interna)
CONSULTAS_ZERO = {
    "fatos órfãos de cliente": "SELECT COUNT(*) FROM fato_vendas f LEFT JOIN dim_cliente d USING (sk_cliente) WHERE d.sk_cliente IS NULL",
    "fatos órfãos de produto": "SELECT COUNT(*) FROM fato_vendas f LEFT JOIN dim_produto d USING (sk_produto) WHERE d.sk_produto IS NULL",
    "fatos órfãos de vendedor": "SELECT COUNT(*) FROM fato_vendas f LEFT JOIN dim_vendedor d USING (sk_vendedor) WHERE d.sk_vendedor IS NULL",
    "fatos órfãos de pagamento": "SELECT COUNT(*) FROM fato_vendas f LEFT JOIN dim_pagamento d USING (sk_tipo_pagamento) WHERE d.sk_tipo_pagamento IS NULL",
    "fatos órfãos de data de compra": "SELECT COUNT(*) FROM fato_vendas f LEFT JOIN dim_tempo d ON d.sk_tempo = f.sk_tempo_compra WHERE d.sk_tempo IS NULL",
    "valor_total_item <> preco + frete": "SELECT COUNT(*) FROM fato_vendas WHERE valor_total_item <> preco + valor_frete",
    "pedido com mais de uma nota": "SELECT COUNT(*) FROM (SELECT order_id FROM fato_vendas GROUP BY order_id HAVING COUNT(DISTINCT nota_avaliacao) > 1) x",
    "pedido com mais de um tipo de pagamento": "SELECT COUNT(*) FROM (SELECT order_id FROM fato_vendas GROUP BY order_id HAVING COUNT(DISTINCT sk_tipo_pagamento) > 1) x",
    "entregue sem dias_para_entrega": "SELECT COUNT(*) FROM fato_vendas WHERE sk_tempo_entrega <> -1 AND dias_para_entrega IS NULL",
    "não entregue com dias_atraso preenchido": "SELECT COUNT(*) FROM fato_vendas WHERE sk_tempo_entrega = -1 AND dias_atraso IS NOT NULL",
}


def main() -> None:
    esperado = _esperado()
    engine = create_engine(database_url())
    falhas = 0

    print(f"{'Checagem':<50} {'CSV':>16} {'DW':>16}  OK?")
    print("-" * 90)
    with engine.connect() as conn:
        for nome, sql in CONSULTAS_DW.items():
            obtido = float(conn.execute(text(sql)).scalar_one() or 0)
            ok = abs(obtido - float(esperado[nome])) < 0.005
            falhas += not ok
            print(f"{nome:<50} {esperado[nome]:>16,.2f} {obtido:>16,.2f}  {'✓' if ok else '✗'}")

        print(f"\n{'Integridade (esperado = 0)':<50} {'':>16} {'DW':>16}  OK?")
        print("-" * 90)
        for nome, sql in CONSULTAS_ZERO.items():
            obtido = conn.execute(text(sql)).scalar_one()
            ok = obtido == 0
            falhas += not ok
            print(f"{nome:<50} {'':>16} {obtido:>16,}  {'✓' if ok else '✗'}")
    engine.dispose()

    total = len(CONSULTAS_DW) + len(CONSULTAS_ZERO)
    print(f"\n{total - falhas}/{total} checagens passaram.")
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
