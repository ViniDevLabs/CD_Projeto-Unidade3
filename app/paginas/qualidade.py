"""Página "Qualidade dos dados": meses válidos, regras aplicadas e composição das UFs."""

import matplotlib.pyplot as plt
import seaborn as sns
import streamlit as st

import dados

st.title("Qualidade dos dados")
st.markdown(
    "Um mês é **inválido** quando a fonte tem um problema que o deixaria errado: a distribuidora "
    "não publicou o arquivo, o arquivo tem erro, repete o ano anterior ou tem o mês zerado. Os "
    "meses inválidos ficam fora do treino e da avaliação, sem imputação. As regras estão no "
    "dicionário de dados (`data/processed/dicionario_dados.md`)."
)
level = st.radio("Nível", list(dados.SERIES_FILES), horizontal=True)
series = dados.load_series(level)

# Meses válidos por unidade e ano
valid_months = series.pivot_table(
    index="uf", columns="ano", values="valido", aggfunc="sum"
)
fig, ax = plt.subplots(figsize=(9, 8))
sns.heatmap(
    valid_months,
    ax=ax,
    cmap=sns.light_palette("#1F4E79", as_cmap=True),
    vmin=0,
    vmax=12,
    annot=True,
    fmt=".0f",
    cbar=False,
    linewidths=0.5,
    linecolor="#DDDDDD",
    yticklabels=True,
)
ax.set(title="Meses válidos (de 12)", xlabel="Ano", ylabel="UF")
ax.tick_params(axis="y", rotation=0)
st.pyplot(fig, width="content")

# Relatório de qualidade do nível escolhido e da coleta
st.subheader("Regras aplicadas")
quality = dados.load_csv(dados.REPORTS / "qualidade_preparacao.csv")
if quality is not None:
    st.dataframe(
        quality[quality["nivel"].isin([dados.LEVEL_CODES[level], "coleta"])],
        hide_index=True,
        column_config={"casos": st.column_config.TextColumn(width="large")},
    )

# Distribuidoras de uma UF, ano a ano (UCs residenciais, em mil)
st.subheader("Composição das UFs")
composition = dados.load_csv(dados.PROCESSED / "composicao_uf_ano.csv")
if composition is not None:
    uf = st.selectbox("UF", sorted(composition["uf"].unique()))
    st.dataframe(
        composition[composition["uf"] == uf]
        .pivot_table(index="distribuidora", columns="ano", values="ucs", aggfunc="sum")
        .div(1e3)
        .round(1)
    )
