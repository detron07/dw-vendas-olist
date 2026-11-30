"""Coleta os números da limpeza durante o ETL e gera docs/relatorio_etl.md."""

from datetime import datetime
from pathlib import Path


def fmt(valor) -> str:
    """Formata números no padrão brasileiro (1.234 / 1.234,56)."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return str(valor)
    if isinstance(valor, int) or float(valor).is_integer():
        return f"{int(valor):,}".replace(",", ".")
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


class Relatorio:
    def __init__(self) -> None:
        self.secoes: dict[str, list[tuple[str, object]]] = {}

    def add(self, secao: str, descricao: str, valor) -> None:
        self.secoes.setdefault(secao, []).append((descricao, valor))

    def imprimir(self) -> None:
        for secao, itens in self.secoes.items():
            print(f"\n  {secao}")
            for descricao, valor in itens:
                print(f"    - {descricao}: {fmt(valor)}")

    def salvar(self, caminho: Path) -> None:
        linhas = [
            "# Relatório do ETL — DW Olist",
            "",
            f"Gerado automaticamente por `python -m etl.main` em "
            f"{datetime.now():%d/%m/%Y %H:%M}.",
            "",
        ]
        for secao, itens in self.secoes.items():
            linhas += [f"## {secao}", "", "| Item | Valor |", "|---|---:|"]
            linhas += [f"| {descricao} | {fmt(valor)} |" for descricao, valor in itens]
            linhas.append("")
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text("\n".join(linhas), encoding="utf-8")
