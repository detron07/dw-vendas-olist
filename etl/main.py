"""Executa o pipeline completo: python -m etl.main [--sem-carga]"""

import argparse
import time

from etl.config import RELATORIO_ETL
from etl.extract import extrair
from etl.load import carregar
from etl.transform import transformar


def main() -> None:
    parser = argparse.ArgumentParser(description="ETL do DW Olist (Esquema Estrela)")
    parser.add_argument("--sem-carga", action="store_true",
                        help="executa só extração e transformação, sem acessar o banco")
    args = parser.parse_args()

    inicio = time.perf_counter()

    print("1/3 Extração")
    dados = extrair()

    print("\n2/3 Transformação")
    tabelas, relatorio = transformar(dados)
    relatorio.imprimir()

    if args.sem_carga:
        print("\n3/3 Carga ignorada (--sem-carga)")
    else:
        print("\n3/3 Carga")
        carregar(tabelas)

    relatorio.salvar(RELATORIO_ETL)
    print(f"\nRelatório salvo em {RELATORIO_ETL.relative_to(RELATORIO_ETL.parents[1])}")
    print(f"ETL concluído em {time.perf_counter() - inicio:.1f}s")


if __name__ == "__main__":
    main()
