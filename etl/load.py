"""Carga: recria o esquema (01_ddl.sql) e insere dimensões e fato numa única transação."""

import csv
import io

import pandas as pd
from sqlalchemy import create_engine, text

from etl.config import SQL_DDL, database_url

# Dimensões primeiro, fato por último (respeita as chaves estrangeiras)
ORDEM_CARGA = [
    "dim_tempo",
    "dim_cliente",
    "dim_produto",
    "dim_vendedor",
    "dim_pagamento",
    "fato_vendas",
]


def _copy_from_csv(tabela, conn, colunas, linhas):
    """Insere via COPY do PostgreSQL (bem mais rápido que INSERTs em lote)."""
    buffer = io.StringIO()
    csv.writer(buffer).writerows(linhas)
    buffer.seek(0)
    lista_colunas = ", ".join(f'"{c}"' for c in colunas)
    with conn.connection.cursor() as cur:
        cur.copy_expert(f"COPY {tabela.name} ({lista_colunas}) FROM STDIN WITH CSV", buffer)


def carregar(tabelas: dict[str, pd.DataFrame]) -> dict[str, int]:
    engine = create_engine(database_url())
    contagens = {}
    # Transação única: se qualquer etapa falhar, nada fica carregado pela metade
    with engine.begin() as conn:
        conn.exec_driver_sql(SQL_DDL.read_text(encoding="utf-8"))
        print(f"  [load] esquema recriado a partir de {SQL_DDL.name}")
        for nome in ORDEM_CARGA:
            tabelas[nome].to_sql(nome, conn, if_exists="append", index=False, method=_copy_from_csv)
            contagens[nome] = conn.execute(text(f"SELECT COUNT(*) FROM {nome}")).scalar_one()
            print(f"  [load] {nome:<15} {contagens[nome]:>9,} linhas")
    engine.dispose()
    return contagens
