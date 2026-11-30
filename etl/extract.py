"""Extração: leitura dos CSVs originais da Olist (9 tabelas OLTP)."""

from pathlib import Path

import pandas as pd

from etl.config import RAW_DIR

ARQUIVOS = {
    "orders": "olist_orders_dataset.csv",
    "order_items": "olist_order_items_dataset.csv",
    "order_payments": "olist_order_payments_dataset.csv",
    "order_reviews": "olist_order_reviews_dataset.csv",
    "customers": "olist_customers_dataset.csv",
    "products": "olist_products_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "geolocation": "olist_geolocation_dataset.csv",
    "category_translation": "product_category_name_translation.csv",
}

COLUNAS_DATA = {
    "orders": [
        "order_purchase_timestamp",
        "order_approved_at",
        "order_delivered_carrier_date",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
    ],
    "order_items": ["shipping_limit_date"],
    "order_reviews": ["review_creation_date", "review_answer_timestamp"],
}

# CEPs são lidos como texto para preservar zeros à esquerda (ex.: "01037")
COLUNAS_TEXTO = {
    "customers": ["customer_zip_code_prefix"],
    "sellers": ["seller_zip_code_prefix"],
    "geolocation": ["geolocation_zip_code_prefix"],
}

# A geolocalização tem 1 milhão de linhas; só precisamos de CEP -> cidade/UF
COLUNAS_USADAS = {
    "geolocation": ["geolocation_zip_code_prefix", "geolocation_city", "geolocation_state"],
}


def extrair(raw_dir: Path = RAW_DIR) -> dict[str, pd.DataFrame]:
    faltando = [arq for arq in ARQUIVOS.values() if not (raw_dir / arq).exists()]
    if faltando:
        raise FileNotFoundError(
            f"CSVs não encontrados em {raw_dir}: {', '.join(faltando)}.\n"
            "Baixe o dataset em https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce "
            "e descompacte o zip em data/raw/."
        )

    dados = {}
    for nome, arquivo in ARQUIVOS.items():
        df = pd.read_csv(
            raw_dir / arquivo,
            encoding="utf-8-sig",  # a tabela de tradução vem com BOM
            dtype={col: str for col in COLUNAS_TEXTO.get(nome, [])},
            usecols=COLUNAS_USADAS.get(nome),
        )
        for col in COLUNAS_DATA.get(nome, []):
            df[col] = pd.to_datetime(df[col])
        dados[nome] = df
        print(f"  [extract] {arquivo:<42} {len(df):>9,} linhas")
    return dados
