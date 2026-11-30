"""Dashboard do DW Olist.

Uso (na raiz do projeto): streamlit run dashboard/app.py

Todas as consultas rodam direto no Esquema Estrela do PostgreSQL; os filtros
de ano e região viram cláusulas WHERE sobre dim_tempo e dim_cliente.
"""

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
from sqlalchemy import bindparam, create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from etl.config import MESES_PT, RELATORIO_ETL, database_url  # noqa: E402

st.set_page_config(page_title="DW Olist", page_icon="📦", layout="wide")

# Paleta validada (light/dark) — slot 1 azul, slot 2 laranja
PALETA = {
    "light": {"serie1": "#257de0", "serie2": "#f47230", "neutro": "#c2c2c2", "texto": "#191919"},
    "dark": {"serie1": "#338ced", "serie2": "#e76624", "neutro": "#474747", "texto": "#efefef"},
}
tema = getattr(getattr(st.context, "theme", None), "type", None) or "light"
COR = PALETA.get(tema, PALETA["light"])

REGIOES = ["Centro-Oeste", "Nordeste", "Norte", "Sudeste", "Sul"]


# ----------------------------------------------------------------------------
# Acesso ao banco
# ----------------------------------------------------------------------------

@st.cache_resource
def engine():
    return create_engine(database_url())


@st.cache_data(ttl=600, show_spinner=False)
def consultar(sql: str, anos: tuple[int, ...], regioes: tuple[str, ...]) -> pd.DataFrame:
    """Executa a consulta sobre o CTE "base" (fato + tempo de compra + cliente filtrados)."""
    base = """
        WITH base AS (
            SELECT f.*, t.ano, t.mes, c.regiao AS regiao_cliente, c.estado AS uf_cliente
            FROM fato_vendas f
            JOIN dim_tempo   t ON t.sk_tempo   = f.sk_tempo_compra
            JOIN dim_cliente c ON c.sk_cliente = f.sk_cliente
            WHERE t.ano IN :anos AND c.regiao IN :regioes
        )
    """
    stmt = text(base + sql).bindparams(
        bindparam("anos", expanding=True), bindparam("regioes", expanding=True)
    )
    with engine().connect() as conn:
        return pd.read_sql(stmt, conn, params={"anos": list(anos), "regioes": list(regioes)})


@st.cache_data(ttl=600, show_spinner=False)
def anos_disponiveis() -> list[int]:
    with engine().connect() as conn:
        return [r[0] for r in conn.execute(text(
            "SELECT DISTINCT t.ano FROM fato_vendas f "
            "JOIN dim_tempo t ON t.sk_tempo = f.sk_tempo_compra ORDER BY 1"
        ))]


# ----------------------------------------------------------------------------
# Formatação pt-BR
# ----------------------------------------------------------------------------

def num(valor: float, casas: int = 0) -> str:
    return f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def brl(valor: float) -> str:
    if abs(valor) >= 1_000_000:
        return f"R$ {num(valor / 1_000_000, 2)} mi"
    if abs(valor) >= 10_000:
        return f"R$ {num(valor / 1_000, 1)} mil"
    return f"R$ {num(valor, 2)}"


# Rótulos de eixo em reais no padrão brasileiro (Vega expression)
EIXO_BRL = (
    "datum.value >= 1000000 ? 'R$ ' + replace(format(datum.value / 1000000, '.1f'), '.', ',') + ' mi'"
    " : datum.value >= 1000 ? 'R$ ' + format(datum.value / 1000, '.0f') + ' mil'"
    " : 'R$ ' + format(datum.value, '.0f')"
)
EIXO_PCT = "replace(format(datum.value, '.0f'), '.', ',') + '%'"
EIXO_NOTA = "replace(format(datum.value, '.1f'), '.', ',')"


def tabela(df: pd.DataFrame, rotulo: str = "Ver tabela") -> None:
    with st.expander(rotulo):
        st.dataframe(df, hide_index=True, width="stretch")


def barras_horizontais(df, categoria, valor, titulo_valor, eixo_expr, tooltip, altura=None, espessura=0.7):
    """Barras horizontais de série única, ordenadas, com tooltip por barra."""
    altura = altura or max(160, 26 * len(df))
    return (
        alt.Chart(df)
        .mark_bar(color=COR["serie1"], cornerRadiusEnd=4, height={"band": espessura})
        .encode(
            y=alt.Y(f"{categoria}:N", sort="-x", title=None, axis=alt.Axis(labelLimit=220)),
            x=alt.X(f"{valor}:Q", title=titulo_valor, axis=alt.Axis(labelExpr=eixo_expr, tickCount=5)),
            tooltip=tooltip,
        )
        .properties(height=altura)
    )


# ----------------------------------------------------------------------------
# Layout
# ----------------------------------------------------------------------------

st.title("Data Warehouse Olist — Vendas")
st.caption(
    "Esquema Estrela no PostgreSQL · grão: item de pedido · "
    "dados públicos da Olist (set/2016 a out/2018)"
)

try:
    anos = anos_disponiveis()
except Exception as erro:  # banco fora do ar ou ETL não executado
    st.error(
        "Não foi possível conectar ao DW. Suba o banco (`docker compose up -d`) e rode "
        f"o ETL (`python -m etl.main`).\n\nDetalhe: {erro}"
    )
    st.stop()

# Filtros: uma única linha acima de tudo que eles afetam
col_ano, col_regiao = st.columns([1, 2])
anos_sel = col_ano.multiselect("Ano da compra", anos, default=anos)
regioes_sel = col_regiao.multiselect("Região do cliente", REGIOES, default=REGIOES)

if not anos_sel or not regioes_sel:
    st.info("Selecione pelo menos um ano e uma região.")
    st.stop()

filtros = (tuple(anos_sel), tuple(regioes_sel))

# ---- KPIs ------------------------------------------------------------------
kpi = consultar(
    """
    , pedidos AS (
        SELECT DISTINCT order_id, nota_avaliacao, dias_atraso, sk_tempo_entrega FROM base
    )
    SELECT
        (SELECT SUM(valor_total_item) FROM base)                                   AS faturamento,
        (SELECT COUNT(*) FROM pedidos)                                             AS pedidos,
        (SELECT COUNT(DISTINCT sk_cliente) FROM base)                              AS clientes,
        (SELECT AVG(nota_avaliacao) FROM pedidos)                                  AS nota_media,
        (SELECT 100.0 * COUNT(*) FILTER (WHERE dias_atraso > 0) / NULLIF(COUNT(*), 0)
           FROM pedidos WHERE sk_tempo_entrega <> -1)                              AS taxa_atraso
    """,
    *filtros,
).iloc[0]

if not kpi["pedidos"]:
    st.warning("Nenhuma venda para os filtros selecionados.")
    st.stop()

k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Faturamento", brl(kpi["faturamento"]))
k2.metric("Pedidos", num(kpi["pedidos"]))
k3.metric("Ticket médio", brl(kpi["faturamento"] / kpi["pedidos"]))
k4.metric("Nota média", num(kpi["nota_media"], 2) + " / 5")
k5.metric("Pedidos com atraso", num(kpi["taxa_atraso"], 1) + "%")

st.divider()

# ---- Linha 1: evolução mensal | faturamento por região ----------------------
c1, c2 = st.columns([3, 2])

with c1:
    st.subheader("Faturamento mensal")
    mensal = consultar(
        """
        SELECT ano, mes, COUNT(DISTINCT order_id) AS pedidos, SUM(valor_total_item) AS faturamento
        FROM base GROUP BY ano, mes HAVING COUNT(DISTINCT order_id) >= 10 ORDER BY ano, mes
        """,
        *filtros,
    )
    mensal["mes_ano"] = [f"{MESES_PT[m - 1][:3]}/{str(a)[2:]}" for a, m in zip(mensal["ano"], mensal["mes"])]
    mensal["Faturamento"] = mensal["faturamento"].map(brl)
    mensal["Pedidos"] = mensal["pedidos"].map(num)

    ordem = mensal["mes_ano"].tolist()
    hover = alt.selection_point(fields=["mes_ano"], nearest=True, on="pointerover", empty=False)
    x = alt.X("mes_ano:O", sort=ordem, title=None, axis=alt.Axis(labelAngle=-45))
    y = alt.Y("faturamento:Q", title=None, axis=alt.Axis(labelExpr=EIXO_BRL, tickCount=5))
    base_linha = alt.Chart(mensal).encode(x=x)
    grafico = alt.layer(
        base_linha.mark_line(color=COR["serie1"], strokeWidth=2).encode(y=y),
        base_linha.mark_point(color=COR["serie1"], filled=True, size=70)
        .encode(y=y, opacity=alt.condition(hover, alt.value(1), alt.value(0))),
        base_linha.mark_rule(color=COR["neutro"])
        .encode(
            opacity=alt.condition(hover, alt.value(1), alt.value(0)),
            tooltip=[alt.Tooltip("mes_ano:N", title="Mês"), "Faturamento:N", "Pedidos:N"],
        )
        .add_params(hover),
    ).properties(height=320)
    st.altair_chart(grafico, width="stretch")
    st.caption("Meses com menos de 10 pedidos (início de 2016 e set/2018) foram omitidos.")
    tabela(mensal[["mes_ano", "Pedidos", "Faturamento"]].rename(columns={"mes_ano": "Mês"}))

with c2:
    st.subheader("Faturamento por região")
    regiao = consultar(
        """
        SELECT regiao_cliente AS regiao, COUNT(DISTINCT order_id) AS pedidos,
               SUM(valor_total_item) AS faturamento
        FROM base GROUP BY regiao_cliente ORDER BY faturamento DESC
        """,
        *filtros,
    )
    regiao["Participação"] = (100 * regiao["faturamento"] / regiao["faturamento"].sum()).map(lambda v: num(v, 1) + "%")
    regiao["Faturamento"] = regiao["faturamento"].map(brl)
    regiao["Pedidos"] = regiao["pedidos"].map(num)
    st.altair_chart(
        barras_horizontais(
            regiao, "regiao", "faturamento", None, EIXO_BRL,
            [alt.Tooltip("regiao:N", title="Região"), "Faturamento:N", "Participação:N", "Pedidos:N"],
            altura=320, espessura=0.45,
        ),
        width="stretch",
    )
    tabela(regiao[["regiao", "Pedidos", "Faturamento", "Participação"]].rename(columns={"regiao": "Região"}))

st.divider()

# ---- Linha 2: atraso x nota | atraso por UF ---------------------------------
c3, c4 = st.columns(2)

with c3:
    st.subheader("Atraso derruba a nota do cliente")
    faixas = consultar(
        """
        , pedidos AS (
            SELECT DISTINCT order_id, dias_atraso, nota_avaliacao, sk_tempo_entrega
            FROM base WHERE nota_avaliacao IS NOT NULL
        )
        SELECT
            CASE
                WHEN sk_tempo_entrega = -1 THEN 7
                WHEN dias_atraso <= -14 THEN 1
                WHEN dias_atraso <= -7  THEN 2
                WHEN dias_atraso <= 0   THEN 3
                WHEN dias_atraso <= 7   THEN 4
                WHEN dias_atraso <= 14  THEN 5
                ELSE 6
            END AS ordem,
            COUNT(*) AS pedidos,
            AVG(nota_avaliacao) AS nota_media
        FROM pedidos GROUP BY 1 ORDER BY 1
        """,
        *filtros,
    )
    # (linha 1 do rótulo, linha 2 do rótulo) — o eixo quebra no "|"
    nomes = {
        1: ("Adiantado", "14+ dias"), 2: ("Adiantado", "7–13 dias"), 3: ("No prazo", "0–6 dias antes"),
        4: ("Atraso", "1–7 dias"), 5: ("Atraso", "8–14 dias"), 6: ("Atraso", "15+ dias"),
        7: ("Não", "entregue"),
    }
    faixas["faixa"] = faixas["ordem"].map(lambda o: "|".join(nomes[o]))
    faixas["Entrega"] = faixas["ordem"].map(lambda o: " ".join(nomes[o]))
    faixas["grupo"] = faixas["ordem"].map(lambda o: "No prazo" if o <= 3 else "Atrasado ou não entregue")
    faixas["Nota média"] = faixas["nota_media"].map(lambda v: num(v, 2))
    faixas["Pedidos"] = faixas["pedidos"].map(num)
    faixas["rotulo"] = faixas["nota_media"].map(lambda v: num(v, 1))

    x = alt.X("faixa:N", sort=["|".join(n) for n in nomes.values()], title=None,
              axis=alt.Axis(labelAngle=0, labelExpr="split(datum.label, '|')"))
    barras = alt.Chart(faixas).mark_bar(cornerRadiusEnd=4, width={"band": 0.6}).encode(
        x=x,
        y=alt.Y("nota_media:Q", title="Nota média (1 a 5)", scale=alt.Scale(domain=[0, 5])),
        color=alt.Color(
            "grupo:N",
            scale=alt.Scale(domain=["No prazo", "Atrasado ou não entregue"], range=[COR["serie1"], COR["serie2"]]),
            legend=alt.Legend(title=None, orient="top"),
        ),
        tooltip=["Entrega:N", "Nota média:N", "Pedidos:N"],
    )
    # Rótulos visíveis: o laranja tem contraste < 3:1 no tema claro
    rotulos = alt.Chart(faixas).mark_text(dy=-8, fontSize=12, color=COR["texto"]).encode(
        x=x, y="nota_media:Q", text="rotulo:N"
    )
    st.altair_chart((barras + rotulos).properties(height=340), width="stretch")
    tabela(faixas[["Entrega", "grupo", "Pedidos", "Nota média"]].rename(columns={"grupo": "Grupo"}))

with c4:
    st.subheader("Pedidos atrasados por UF do cliente")
    uf = consultar(
        """
        , pedidos AS (
            SELECT DISTINCT order_id, uf_cliente, dias_atraso, dias_para_entrega
            FROM base WHERE sk_tempo_entrega <> -1
        )
        SELECT uf_cliente AS uf, COUNT(*) AS entregues,
               100.0 * COUNT(*) FILTER (WHERE dias_atraso > 0) / COUNT(*) AS taxa_atraso,
               AVG(dias_para_entrega) AS prazo_medio
        FROM pedidos GROUP BY uf_cliente HAVING COUNT(*) >= 30
        """,
        *filtros,
    )
    uf["Atraso"] = uf["taxa_atraso"].map(lambda v: num(v, 1) + "%")
    uf["Prazo médio"] = uf["prazo_medio"].map(lambda v: num(v, 1) + " dias")
    uf["Pedidos entregues"] = uf["entregues"].map(num)
    st.altair_chart(
        barras_horizontais(
            uf, "uf", "taxa_atraso", "% de pedidos entregues após o prazo", EIXO_PCT,
            [alt.Tooltip("uf:N", title="UF"), "Atraso:N", "Prazo médio:N", "Pedidos entregues:N"],
            altura=340 if len(uf) <= 12 else None,
        ),
        width="stretch",
    )
    st.caption("UFs com pelo menos 30 pedidos entregues no filtro.")
    tabela(uf.sort_values("taxa_atraso", ascending=False)[["uf", "Pedidos entregues", "Atraso", "Prazo médio"]]
           .rename(columns={"uf": "UF"}))

st.divider()

# ---- Linha 3: piores categorias | meios de pagamento ------------------------
c5, c6 = st.columns(2)

with c5:
    st.subheader("Categorias com pior avaliação")
    categorias = consultar(
        """
        SELECT p.categoria, COUNT(b.nota_avaliacao) AS avaliacoes, AVG(b.nota_avaliacao) AS nota_media,
               100.0 * COUNT(*) FILTER (WHERE b.nota_avaliacao <= 2) / COUNT(b.nota_avaliacao) AS pct_ruins
        FROM base b JOIN dim_produto p ON p.sk_produto = b.sk_produto
        GROUP BY p.categoria HAVING COUNT(b.nota_avaliacao) >= 100
        ORDER BY nota_media ASC LIMIT 10
        """,
        *filtros,
    )
    categorias["Nota média"] = categorias["nota_media"].map(lambda v: num(v, 2))
    categorias["Notas 1 e 2"] = categorias["pct_ruins"].map(lambda v: num(v, 1) + "%")
    categorias["Avaliações"] = categorias["avaliacoes"].map(num)
    grafico = (
        alt.Chart(categorias)
        .mark_bar(color=COR["serie1"], cornerRadiusEnd=4, height={"band": 0.7})
        .encode(
            y=alt.Y("categoria:N", sort="x", title=None, axis=alt.Axis(labelLimit=220)),
            x=alt.X("nota_media:Q", title="Nota média (1 a 5)", scale=alt.Scale(domain=[0, 5]),
                    axis=alt.Axis(labelExpr=EIXO_NOTA)),
            tooltip=[alt.Tooltip("categoria:N", title="Categoria"), "Nota média:N", "Notas 1 e 2:N", "Avaliações:N"],
        )
        .properties(height=320)
    )
    st.altair_chart(grafico, width="stretch")
    st.caption("Categorias com pelo menos 100 itens avaliados no filtro.")
    tabela(categorias[["categoria", "Avaliações", "Nota média", "Notas 1 e 2"]].rename(columns={"categoria": "Categoria"}))

with c6:
    st.subheader("Meios de pagamento")
    pagamentos = consultar(
        """
        , pedidos AS (
            SELECT order_id, sk_tipo_pagamento, SUM(valor_total_item) AS valor FROM base
            GROUP BY order_id, sk_tipo_pagamento
        )
        SELECT d.tipo_pagamento, COUNT(*) AS pedidos, SUM(p.valor) AS faturamento,
               AVG(p.valor) AS ticket, AVG(d.numero_parcelas) AS parcelas
        FROM pedidos p JOIN dim_pagamento d ON d.sk_tipo_pagamento = p.sk_tipo_pagamento
        WHERE d.sk_tipo_pagamento <> -1
        GROUP BY d.tipo_pagamento ORDER BY faturamento DESC
        """,
        *filtros,
    )
    pagamentos["participacao"] = 100 * pagamentos["faturamento"] / pagamentos["faturamento"].sum()
    pagamentos["Participação"] = pagamentos["participacao"].map(lambda v: num(v, 1) + "%")
    pagamentos["Faturamento"] = pagamentos["faturamento"].map(brl)
    pagamentos["Ticket médio"] = pagamentos["ticket"].map(brl)
    pagamentos["Parcelas (média)"] = pagamentos["parcelas"].map(lambda v: num(v, 1))
    pagamentos["Pedidos"] = pagamentos["pedidos"].map(num)
    st.altair_chart(
        barras_horizontais(
            pagamentos, "tipo_pagamento", "participacao", "% do faturamento", EIXO_PCT,
            [alt.Tooltip("tipo_pagamento:N", title="Meio"), "Participação:N", "Faturamento:N",
             "Ticket médio:N", "Parcelas (média):N"],
            altura=320, espessura=0.45,
        ),
        width="stretch",
    )
    st.caption("Considera o pagamento principal (de maior valor) de cada pedido.")
    tabela(pagamentos[["tipo_pagamento", "Pedidos", "Faturamento", "Participação", "Ticket médio", "Parcelas (média)"]]
           .rename(columns={"tipo_pagamento": "Meio de pagamento"}))

st.divider()

with st.expander("Números da limpeza no ETL (docs/relatorio_etl.md)"):
    if RELATORIO_ETL.exists():
        st.markdown(RELATORIO_ETL.read_text(encoding="utf-8"))
    else:
        st.info("Rode `python -m etl.main` para gerar o relatório.")
