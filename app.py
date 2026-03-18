import streamlit as st
import pandas as pd
import psycopg2
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime
import io

# ─────────────────────────────────────────────
# Configuração da página
# ─────────────────────────────────────────────
st.set_page_config(
    page_title="Clientes sem Compra",
    page_icon="💤",
    layout="wide"
)

st.markdown("""
<style>
    .metric-card {
        background-color: #ffffff;
        padding: 20px;
        border-radius: 10px;
        box-shadow: 0 4px 6px rgba(0,0,0,0.1);
        text-align: center;
    }
</style>
""", unsafe_allow_html=True)


# ─────────────────────────────────────────────
# Conexão — aponta para o Neon Cloud (seção [postgres] do secrets.toml)
# ─────────────────────────────────────────────
@st.cache_resource
def get_connection():
    """
    Conecta ao banco Neon Cloud usando st.secrets["postgres"].
    No banco local o script usava "postgres_local"; aqui usamos "postgres"
    pois é a seção configurada no secrets.toml para o Neon.
    """
    try:
        db = st.secrets["postgres"]
        conn = psycopg2.connect(
            host=db["host"],
            database=db["database"],
            user=db["user"],
            password=db["password"],
            port=db["port"],
            # Neon exige SSL — garante conexão estável
            sslmode="require",
            connect_timeout=10,
        )
        return conn
    except Exception as e:
        st.error(f"Erro ao conectar ao banco de dados: {e}")
        return None


# ─────────────────────────────────────────────
# Helpers de reconexão
# ─────────────────────────────────────────────
def _run_query(query: str, conn, retries: int = 3) -> pd.DataFrame:
    """
    Executa uma query com retry automático em caso de queda de SSL/conexão.
    Centraliza o padrão que estava repetido em cada função do script original.
    """
    import time
    for attempt in range(retries):
        try:
            return pd.read_sql(query, conn)
        except Exception as e:
            msg = str(e).lower()
            is_conn_error = any(k in msg for k in ("ssl", "connection", "closed", "server closed"))
            if is_conn_error and attempt < retries - 1:
                st.warning(f"⚠️ Conexão perdida. Reconectando… (tentativa {attempt + 1}/{retries})")
                get_connection.clear()
                time.sleep(2)
                conn = get_connection()
                if not conn:
                    st.error("❌ Não foi possível reconectar.")
                    return pd.DataFrame()
            else:
                st.error(f"Erro na query: {e}")
                return pd.DataFrame()
    return pd.DataFrame()


# ─────────────────────────────────────────────
# Carregamento de dados auxiliares
# ─────────────────────────────────────────────
@st.cache_data(ttl=3600)
def get_vendedores(_conn):
    """
    Retorna dict {código: nome} dos vendedores que têm vendas,
    excluindo o vendedor interno (código '2').
    Query idêntica ao original — estrutura das tabelas não mudou.
    """
    query = """
    SELECT DISTINCT ven.vendedor, ven.nome
    FROM vendedores ven
    INNER JOIN vendas v ON v.vendedor::text = ven.vendedor::text
    WHERE v.vendedor != '2'
    ORDER BY ven.nome
    """
    df = _run_query(query, _conn)
    if df.empty:
        st.warning("Nenhum vendedor encontrado.")
        return {}
    return dict(zip(df["vendedor"].astype(str), df["nome"]))


@st.cache_data(ttl=3600)
def get_fornecedores(_conn):
    """
    No banco local havia um filtro fixo: WHERE fornecedor IN (11588).
    No Neon os códigos de fornecedor foram preservados (coluna original),
    mas os nomes foram anonimizados ("Borges & Cia Ltda", etc.).

    AJUSTE: removemos o filtro por código e retornamos todos os fornecedores
    disponíveis no banco anonimizado para que o usuário escolha na UI.
    Se quiser restringir a um subconjunto, basta descomentar o WHERE abaixo.
    """
    query = """
    SELECT DISTINCT nome_fornecedor
    FROM mercadorias
    """
    df = _run_query(query, _conn)
    if df.empty:
        return []
    return df["nome_fornecedor"].tolist()


@st.cache_data(ttl=3600)
def get_cidades(_conn):
    """
    No Neon as cidades são fictícias ("Cidade Xi", "Cidade Gama", etc.).
    A query agrega faturamento por cidade — no banco anonimizado valor_liq
    já é FLOAT, então não precisamos do REPLACE/CAST de string para número.

    AJUSTE: substituímos o REPLACE(REPLACE(REPLACE(...))::NUMERIC por v.valor_liq diretamente.
    """
    query = """
    SELECT
        c.cidade,
        SUM(v.valor_liq::numeric) AS vv
    FROM clientes c
    INNER JOIN vendas v ON v.cliente = c.cliente
    WHERE c.cidade IS NOT NULL
      AND c.uf IS NOT NULL          
    GROUP BY c.cidade
    ORDER BY c.cidade
    """
    df = _run_query(query, _conn)
    if df.empty:
        return []
    return df["cidade"].tolist()


@st.cache_data(ttl=3600)
def get_periodo_vendas(_conn):
    """Retorna min e max de data_emissao da tabela vendas."""
    query = """
    SELECT
        MIN(data_emissao) AS data_inicial,
        MAX(data_emissao) AS data_final
    FROM vendas
    """
    df = _run_query(query, _conn)
    if df.empty:
        return None, None
    return df.iloc[0]["data_inicial"], df.iloc[0]["data_final"]


# ─────────────────────────────────────────────
# Query principal — clientes sem compra
# ─────────────────────────────────────────────
@st.cache_data(ttl=600)
def get_clientes_sem_compra(_conn, meses_sem_compra, fornecedores_sel, cidades_sel, vendedores_sel):
    """
    Clientes que não compraram nos últimos X meses.

    AJUSTES em relação ao banco local:
    ─ valor_liq: era string "R$ X.XXX,XX" → agora é FLOAT. Todas as conversões
      REPLACE/CAST foram removidas; o campo é usado diretamente como NUMERIC.
    ─ situacao: campo mantido original (valores 'S', 'A', etc.) — OK.
    ─ antecipado: campo NÃO foi incluído na migração anonimizada.
      Substituímos a referência por c.classificacao (campo que foi migrado).
    ─ limite_aberto: valor anonimizado (fator aleatório), mas coluna existe — OK.
    """

    filtro_vendedor  = ""
    filtro_cidade    = ""
    filtro_fornecedor = ""

    if "Todos" not in vendedores_sel and vendedores_sel:
        lista = "', '".join(vendedores_sel)
        filtro_vendedor = f"AND v.vendedor IN ('{lista}')"

    if "Todas" not in cidades_sel and cidades_sel:
        lista = "', '".join(cidades_sel)
        filtro_cidade = f"AND c.cidade IN ('{lista}')"

    if "Todos" not in fornecedores_sel and fornecedores_sel:
        lista = "', '".join(fornecedores_sel)
        filtro_fornecedor = f"AND m.nome_fornecedor IN ('{lista}')"

    query = f"""
    WITH ultimas_vendas AS (
        SELECT
            v.cliente,
            v.data_emissao                                          AS data_ultima_compra,
            v.vendedor                                              AS ultimo_vendedor_cod,
            ROW_NUMBER() OVER (
                PARTITION BY v.cliente ORDER BY v.data_emissao DESC
            )                                                       AS rn
        FROM vendas v
        JOIN mercadorias m ON v.mercadoria = m.mercadoria
        WHERE v.vendedor != '2'
        {filtro_vendedor}
        {filtro_fornecedor}
    )
    SELECT
        c.cliente::int                                              AS cliente,
        c.raz_social,
        c.cidade,
        uv.ultimo_vendedor_cod::int                                 AS ultimo_vendedor_cod,
        ven.nome                                                    AS nome_vendedor,
        ven.data_desligamento,
        CASE
            WHEN c.situacao = 'S'          THEN 'Suspenso'
            WHEN c.limite_aberto::numeric = 0       THEN 'Suspenso'
            -- campo "antecipado" não foi migrado para o Neon;
            -- usamos classificacao como indicador alternativo
            WHEN c.classificacao = 'A'     THEN 'Antecipado'
            ELSE 'Liberado'
        END                                                         AS situacao,
        c.limite_aberto::numeric                                      AS limite,
        uv.data_ultima_compra,
        (
            (EXTRACT(YEAR  FROM CURRENT_DATE) - EXTRACT(YEAR  FROM uv.data_ultima_compra)) * 12
          + (EXTRACT(MONTH FROM CURRENT_DATE) - EXTRACT(MONTH FROM uv.data_ultima_compra))
        )                                                           AS meses_sem_compra
    FROM ultimas_vendas uv
    JOIN clientes  c   ON uv.cliente = c.cliente
    LEFT JOIN vendedores ven
           ON uv.ultimo_vendedor_cod::text = ven.vendedor::text
    WHERE uv.rn = 1
      AND (
            (EXTRACT(YEAR  FROM CURRENT_DATE) - EXTRACT(YEAR  FROM uv.data_ultima_compra)) * 12
          + (EXTRACT(MONTH FROM CURRENT_DATE) - EXTRACT(MONTH FROM uv.data_ultima_compra))
          ) >= {meses_sem_compra}
    {filtro_cidade}
    ORDER BY meses_sem_compra DESC
    """
    return _run_query(query, _conn)


# ─────────────────────────────────────────────
# Evolução mensal de clientes atendidos
# ─────────────────────────────────────────────
@st.cache_data(ttl=600)
def get_evolucao_clientes(_conn, fornecedores_sel, cidades_sel, vendedores_sel):
    """
    Quantidade de clientes com venda por mês nos últimos 2 anos.

    AJUSTE principal: valor_liq era string → agora é FLOAT.
    Substituímos o bloco REPLACE/CAST por v.valor_liq diretamente.
    """

    filtro_vendedor   = ""
    filtro_cidade     = ""
    filtro_fornecedor = ""

    if "Todos" not in vendedores_sel and vendedores_sel:
        lista = "', '".join(vendedores_sel)
        filtro_vendedor = f"AND v.vendedor IN ('{lista}')"

    if "Todas" not in cidades_sel and cidades_sel:
        lista = "', '".join(cidades_sel)
        filtro_cidade = f"AND c.cidade IN ('{lista}')"

    if "Todos" not in fornecedores_sel and fornecedores_sel:
        lista = "', '".join(fornecedores_sel)
        filtro_fornecedor = f"AND m.nome_fornecedor IN ('{lista}')"

    query = f"""
    WITH vendas_por_cliente AS (
        SELECT
            DATE_TRUNC('month', v.data_emissao)                     AS mes_ref,
            v.cliente,
            SUM(
                CASE
                    WHEN v.tipo = 'V' THEN  v.valor_liq::numeric
                    WHEN v.tipo = 'D' THEN -v.valor_liq::numeric
                    ELSE 0
                END
            )                                                        AS total_venda
        FROM vendas v
        JOIN mercadorias m ON v.mercadoria = m.mercadoria
        JOIN clientes    c ON v.cliente    = c.cliente
        WHERE v.data_emissao >= DATE_TRUNC('year', CURRENT_DATE - INTERVAL '1 year')
          AND v.vendedor != '2'
        {filtro_vendedor}
        {filtro_fornecedor}
        {filtro_cidade}
        GROUP BY DATE_TRUNC('month', v.data_emissao), v.cliente
    )
    SELECT
        TO_CHAR(mes_ref, 'YYYY-MM-DD')                              AS mes_ref,
        COUNT(DISTINCT cliente)                                      AS qtd_clientes_total,
        COUNT(DISTINCT CASE WHEN total_venda > 0 THEN cliente END)  AS qtd_clientes_com_venda
    FROM vendas_por_cliente
    GROUP BY mes_ref
    ORDER BY mes_ref
    """
    return _run_query(query, _conn)


# ─────────────────────────────────────────────
# Layout principal
# ─────────────────────────────────────────────
def main():
    st.title("🎯 Análise de Oportunidades — Clientes")
    st.markdown("---")

    conn = get_connection()
    if not conn:
        return

    data_inicial, data_final = get_periodo_vendas(conn)

    if data_inicial and data_final:
        st.info(f"""
        📊 **Informações sobre a Base de Dados**

        Este aplicativo analisa **apenas pedidos faturados**.

        **Período disponível:** {data_inicial.strftime('%d/%m/%Y')} até {data_final.strftime('%d/%m/%Y')} — atualização diária às 8h.

        ℹ️ Pedidos em aberto ou não faturados não são considerados nesta análise.

        💡 Caso selecione algum filtro abaixo, desmarque a opção "Todos" para que ele seja aplicado.

        ⚠️ O vendedor exibido é o **último** que atendeu o cliente, não necessariamente o atual.
        """)

    st.markdown("---")

    # ── Filtros ──────────────────────────────
    vendedores_dict  = get_vendedores(conn)
    vendedor_opcoes  = ["Todos"] + list(vendedores_dict.values())

    with st.container():
        col_f1, col_f2, col_f3 = st.columns(3)

        meses_sem_compra = 0   # fixo conforme lógica original

        with col_f1:
            fornecedores_lista = get_fornecedores(conn)
            fornecedores_sel   = st.multiselect(
                "Fornecedor", ["Todos"] + fornecedores_lista, default=["Todos"]
            )
            if "Todos" in fornecedores_sel:
                fornecedores_sel = ["Todos"]

        with col_f2:
            cidades_lista = get_cidades(conn)
            cidades_sel   = st.multiselect(
                "Cidade", ["Todas"] + cidades_lista, default=["Todas"]
            )
            if "Todas" in cidades_sel:
                cidades_sel = ["Todas"]

        with col_f3:
            vendedores_sel_report = st.multiselect(
                "Vendedor", vendedor_opcoes, default=["Todos"]
            )
            if "Todos" in vendedores_sel_report:
                vendedores_cod_report = ["Todos"]
            else:
                nome_para_codigo      = {v: k for k, v in vendedores_dict.items()}
                vendedores_cod_report = [
                    nome_para_codigo[n] for n in vendedores_sel_report if n in nome_para_codigo
                ]

    # ── Botão gerar ──────────────────────────
    if st.button("Gerar Relatório", type="primary"):
        with st.spinner("Buscando dados…"):
            df_sem_compra = get_clientes_sem_compra(
                conn, meses_sem_compra,
                fornecedores_sel, cidades_sel, vendedores_cod_report
            )
            df_evolucao = get_evolucao_clientes(
                conn, fornecedores_sel, cidades_sel, vendedores_cod_report
            )

        if df_sem_compra.empty:
            st.info("Nenhum cliente encontrado com os critérios selecionados.")
            return

        st.success(f"Encontrados **{len(df_sem_compra)}** clientes na base de dados.")

        # ── Gráficos de evolução ──────────────
        if not df_evolucao.empty:
            df_evolucao["mes_dt"] = pd.to_datetime(df_evolucao["mes_ref"])
            ano_atual      = datetime.now().year
            df_ano_atual   = df_evolucao[df_evolucao["mes_dt"].dt.year == ano_atual].copy()
            df_ano_anterior= df_evolucao[df_evolucao["mes_dt"].dt.year == (ano_atual - 1)].copy()

            meses_pt = {1:"jan",2:"fev",3:"mar",4:"abr",5:"mai",6:"jun",
                        7:"jul",8:"ago",9:"set",10:"out",11:"nov",12:"dez"}

            for df_graf, titulo, cor, dash in [
                (df_ano_anterior, f"Ano Anterior ({ano_atual-1})", "gray",      "dot"),
                (df_ano_atual,    f"Ano Atual ({ano_atual})",      "royalblue", "solid"),
            ]:
                if df_graf.empty:
                    continue
                df_graf["mes_label"] = df_graf["mes_dt"].apply(
                    lambda x: f"{meses_pt[x.month]}-{str(x.year)[-2:]}"
                )
                icone = "📉" if "Anterior" in titulo else "📈"
                st.markdown(f"### {icone} Evolução de Clientes Atendidos — {titulo}")
                fig = go.Figure()
                fig.add_trace(go.Scatter(
                    x=df_graf["mes_label"],
                    y=df_graf["qtd_clientes_com_venda"],
                    mode="lines+markers+text",
                    text=df_graf["qtd_clientes_com_venda"],
                    textposition="top center",
                    line=dict(color=cor, width=3, dash=dash),
                    marker=dict(size=8),
                ))
                fig.update_layout(
                    title=f"Clientes Atendidos por Mês — {titulo}",
                    xaxis_title="Mês", yaxis_title="Clientes Atendidos",
                    height=400, showlegend=False,
                    plot_bgcolor="rgba(0,0,0,0)",
                    yaxis=dict(showgrid=True, gridcolor="lightgray"),
                    xaxis=dict(showgrid=False),
                )
                st.plotly_chart(fig, use_container_width=True)
                st.markdown("---")

        # ── Distribuição por meses sem compra ─
        st.markdown("### 📊 Distribuição de Clientes por Meses sem Compra")
        dist = (
            df_sem_compra
            .groupby("meses_sem_compra").size()
            .reset_index(name="quantidade")
            .sort_values("meses_sem_compra")
        )
        dist["percentual"] = (dist["quantidade"] / dist["quantidade"].sum() * 100).round(1)
        max_meses = dist["meses_sem_compra"].max()
        colors = px.colors.sample_colorscale(
            "RdYlGn_r", [i / max_meses for i in dist["meses_sem_compra"]]
        )
        fig_dist = go.Figure(go.Bar(
            y=[f"{int(r['meses_sem_compra'])} {'mês' if r['meses_sem_compra'] == 1 else 'meses'}"
               for _, r in dist.iterrows()],
            x=dist["quantidade"],
            orientation="h",
            text=[f"{int(r['quantidade'])} clientes ({r['percentual']}%)" for _, r in dist.iterrows()],
            textposition="auto",
            marker=dict(color=colors, line=dict(color="white", width=1)),
        ))
        fig_dist.update_layout(
            title=dict(text="Quantidade de Clientes por Período sem Compra", x=0.5, xanchor="center"),
            xaxis_title="Quantidade de Clientes", yaxis_title="Período sem Compra",
            height=max(400, len(dist) * 40), showlegend=False,
            plot_bgcolor="rgba(0,0,0,0)",
            yaxis=dict(categoryorder="array", categoryarray=[
                f"{int(r['meses_sem_compra'])} {'mês' if r['meses_sem_compra'] == 1 else 'meses'}"
                for _, r in dist.sort_values("meses_sem_compra", ascending=False).iterrows()
            ]),
        )
        st.plotly_chart(fig_dist, use_container_width=True)

        # ── Pivot por situação ────────────────
        st.markdown("### 📋 Distribuição por Situação do Cliente")
        tab_sit = (
            df_sem_compra
            .groupby(["meses_sem_compra", "situacao"]).size()
            .reset_index(name="quantidade")
        )
        piv_sit = (
            tab_sit.pivot(index="meses_sem_compra", columns="situacao", values="quantidade")
            .fillna(0).astype(int)
        )
        piv_sit["Total"] = piv_sit.sum(axis=1)
        piv_sit.loc["Total"] = piv_sit.sum()
        piv_sit.index = [
            f"{int(i)} {'mês' if i == 1 else 'meses'}" if i != "Total" else "Total Geral"
            for i in piv_sit.index
        ]

        def color_sit(col):
            cores = {"Liberado": "#90EE90", "Antecipado": "#FFD700",
                     "Suspenso": "#FF6B6B", "Total": "#E0E0E0"}
            bg = cores.get(col.name, "#FFFFFF")
            return [f"background-color:{bg}; color:black; font-weight:bold" for _ in col.index]

        st.dataframe(
            piv_sit.style.apply(color_sit, axis=0).format("{:,.0f}"),
            use_container_width=True
        )
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
            piv_sit.to_excel(w, sheet_name="Distribuição por Situação")
        st.download_button("📥 Exportar Distribuição por Situação", buf.getvalue(),
                           f"distribuicao_situacao_{datetime.now().strftime('%Y%m%d')}.xlsx",
                           mime="application/vnd.ms-excel", key="export_situacao")
        st.markdown("---")

        # ── Pivot por vendedor ────────────────
        st.markdown("### 👨‍💼 Distribuição por Vendedor")
        df_sem_compra["status_vendedor"] = df_sem_compra["data_desligamento"].apply(
            lambda x: "Vendedor Desligado" if pd.notnull(x) else "Vendedor Ativo"
        )
        df_sem_compra["vendedor_completo"] = (
            df_sem_compra["nome_vendedor"] + " (" + df_sem_compra["status_vendedor"] + ")"
        )
        tab_vend = (
            df_sem_compra.groupby(["vendedor_completo", "meses_sem_compra"]).size()
            .reset_index(name="quantidade")
        )
        piv_vend = (
            tab_vend.pivot(index="vendedor_completo", columns="meses_sem_compra", values="quantidade")
            .fillna(0).astype(int)
        )
        piv_vend["Total"] = piv_vend.sum(axis=1)
        piv_vend.loc["Total Geral"] = piv_vend.sum()
        piv_vend.columns = [
            f"{int(c)} {'mês' if c == 1 else 'meses'}" if c != "Total" else "Total"
            for c in piv_vend.columns
        ]
        if "Total Geral" in piv_vend.index:
            total_row  = piv_vend.loc[["Total Geral"]]
            other_rows = piv_vend.drop("Total Geral").sort_values("Total", ascending=False)
            piv_vend   = pd.concat([other_rows, total_row])

        st.dataframe(
            piv_vend.style
                .background_gradient(cmap="Reds", axis=1,
                                     subset=[c for c in piv_vend.columns if c != "Total"])
                .format("{:,.0f}")
                .applymap(lambda _: "font-weight:bold", subset=["Total"])
                .apply(lambda x: ["font-weight:bold" if x.name == "Total Geral" else "" for _ in x], axis=1),
            use_container_width=True
        )
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
            piv_vend.to_excel(w, sheet_name="Distribuição por Vendedor")
        st.download_button("📥 Exportar Distribuição por Vendedor", buf.getvalue(),
                           f"distribuicao_vendedor_{datetime.now().strftime('%Y%m%d')}.xlsx",
                           mime="application/vnd.ms-excel", key="export_vendedor")
        st.markdown("---")

        # ── Pivot por cidade ──────────────────
        st.markdown("### 🏙️ Distribuição por Cidade")
        tab_cid = (
            df_sem_compra.groupby(["cidade", "meses_sem_compra"]).size()
            .reset_index(name="quantidade")
        )
        piv_cid = (
            tab_cid.pivot(index="cidade", columns="meses_sem_compra", values="quantidade")
            .fillna(0).astype(int)
        )
        piv_cid["Total"] = piv_cid.sum(axis=1)
        piv_cid.loc["Total Geral"] = piv_cid.sum()
        piv_cid.columns = [
            f"{int(c)} {'mês' if c == 1 else 'meses'}" if c != "Total" else "Total"
            for c in piv_cid.columns
        ]
        if "Total Geral" in piv_cid.index:
            total_row  = piv_cid.loc[["Total Geral"]]
            other_rows = piv_cid.drop("Total Geral").sort_values("Total", ascending=False)
            piv_cid    = pd.concat([other_rows, total_row])

        st.dataframe(
            piv_cid.style
                .background_gradient(cmap="Blues", axis=1,
                                     subset=[c for c in piv_cid.columns if c != "Total"])
                .format("{:,.0f}")
                .applymap(lambda _: "font-weight:bold", subset=["Total"])
                .apply(lambda x: ["font-weight:bold" if x.name == "Total Geral" else "" for _ in x], axis=1),
            use_container_width=True
        )
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
            piv_cid.to_excel(w, sheet_name="Distribuição por Cidade")
        st.download_button("📥 Exportar Distribuição por Cidade", buf.getvalue(),
                           f"distribuicao_cidade_{datetime.now().strftime('%Y%m%d')}.xlsx",
                           mime="application/vnd.ms-excel", key="export_cidade")
        st.markdown("---")

        # ── Tabela detalhada ──────────────────
        st.markdown("### 📋 Detalhamento Completo dos Clientes")
        st.dataframe(
            df_sem_compra.style.format({
                "data_ultima_compra": lambda x: x.strftime("%d/%m/%Y") if pd.notnull(x) else "",
                "meses_sem_compra":   lambda x: f"{int(x)}" if pd.notnull(x) else "",
                "limite":             lambda x: f"R$ {float(x):,.2f}" if pd.notnull(x) else "",
                "cliente":            lambda x: f"{int(x)}" if pd.notnull(x) else "",
                "ultimo_vendedor_cod":lambda x: f"{int(x)}" if pd.notnull(x) else "",
            }),
            use_container_width=True,
            column_config={
                "cliente":             st.column_config.NumberColumn("Cliente",        format="%d"),
                "raz_social":          "Razão Social",
                "cidade":              "Cidade",
                "ultimo_vendedor_cod": st.column_config.NumberColumn("Cód. Vend.",     format="%d"),
                "nome_vendedor":       "Último Vendedor",
                "situacao":            "Situação",
                "limite":              "Limite",
                "data_ultima_compra":  "Última Compra",
                "meses_sem_compra":    "Meses s/ Compra",
            },
        )
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
            df_sem_compra.to_excel(w, index=False, sheet_name="Clientes Sem Compra")
        st.download_button(
            "📥 Exportar Tabela Completa para Excel", buf.getvalue(),
            f"clientes_sem_compra_{datetime.now().strftime('%Y%m%d')}.xlsx",
            mime="application/vnd.ms-excel"
        )

    st.markdown("---")
    st.caption("📌 Utilize os filtros acima para refinar sua busca.")

    # ── WhatsApp ──────────────────────────────
    st.markdown("---")
    wa_num = "5534992182544"
    wa_msg = "Olá! Tenho uma dúvida sobre o relatório de Clientes sem Compra."
    wa_url = f"https://wa.me/{wa_num}?text={wa_msg.replace(' ', '%20')}"

    _, col2, _ = st.columns([1, 2, 1])
    with col2:
        st.markdown(f"""
        <div style="text-align:center;">
            <a href="{wa_url}" target="_blank">
                <button style="background-color:#25D366;color:white;padding:12px 24px;
                    border:none;border-radius:8px;font-size:16px;font-weight:bold;
                    cursor:pointer;display:inline-flex;align-items:center;gap:8px;
                    box-shadow:0 2px 4px rgba(0,0,0,0.2);">
                    <span style="font-size:20px;">💬</span> Contato via WhatsApp
                </button>
            </a>
        </div>
        """, unsafe_allow_html=True)
    st.markdown(
        "<p style='text-align:center;color:gray;font-size:12px;margin-top:10px;'>📱 +55 (34) 99218-2544</p>",
        unsafe_allow_html=True
    )


if __name__ == "__main__":
    main()