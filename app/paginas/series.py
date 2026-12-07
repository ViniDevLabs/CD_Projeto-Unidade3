"""Página "Capitais e estados": a série de uma unidade, com as previsões e as métricas dela."""

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

import dados

st.title("Capitais e estados")
level = st.radio("Nível", list(dados.SERIES_FILES), horizontal=True)
series = dados.visible(dados.load_series(level))
name = st.selectbox("Unidade", sorted(series["nome"].unique()))
unit = series[series["nome"] == name]
code = unit["cod_ibge"].iloc[0]

# Previsões da modelagem (reports/previsoes.csv), quando já existirem
predictions = dados.load_csv(dados.REPORTS / "previsoes.csv")
if predictions is not None:
    predictions = predictions[
        (predictions["nivel"] == dados.LEVEL_CODES[level])
        & (predictions["cod_ibge"] == code)
    ].merge(unit[["ano", "mes", "date"]], on=["ano", "mes"])

# Consumo válido, meses invalidados e previsões (ou, antes da modelagem, a referência sazonal)
fig, ax = plt.subplots(figsize=(12, 4.5))
ax.plot(
    unit["date"], unit["kwh"] / 1e6, color="#1F4E79", linewidth=2.5, label="consumo"
)
invalid = unit[~unit["valido"] & (unit["kwh_bruto"] > 0)]
if not invalid.empty:
    ax.scatter(
        invalid["date"],
        invalid["kwh_bruto"] / 1e6,
        color="#333333",
        marker="x",
        zorder=3,
        label="mês inválido (valor bruto)",
    )
if predictions is None or predictions.empty:
    ax.plot(
        unit["date"],
        unit["kwh_ref"] / 1e6,
        color="#A1C9F4",
        linestyle="--",
        label="referência sazonal",
    )
else:
    for model, table in predictions.groupby("modelo"):
        ax.plot(
            table["date"],
            table["kwh_previsto"] / 1e6,
            color=dados.MODEL_COLORS.get(model, "#333333"),
            linestyle="--",
            label=dados.MODEL_LABELS.get(model, model),
        )
ax.set(ylabel="Consumo residencial (GWh)", xlabel="")
ax.legend(loc="upper left", frameon=False)
ax.spines[["top", "right"]].set_visible(False)
st.pyplot(fig)
st.caption(
    "A referência sazonal prevê cada mês com o mesmo mês do último ano válido. "
    "Os meses inválidos ficam fora do treino e da avaliação."
)

# Métricas da unidade (MAPE, %): validação e, depois de avaliado, o teste cego
metrics, preview = dados.validation_metrics()
test = dados.test_metrics()
if test is not None and not preview:
    metrics = pd.concat([metrics, test])
unit_metrics = metrics[
    (metrics["nivel"] == dados.LEVEL_CODES[level]) & (metrics["cod_ibge"] == code)
]
st.subheader("Erro por ano (MAPE, %)")
if test is not None and not preview:
    st.caption("2022 a 2024: validação; 2025: teste cego, avaliado uma única vez.")
if preview:
    st.info(
        "Prévia com a referência sazonal. Os modelos aparecem aqui quando a modelagem gerar "
        "`reports/metricas_validacao.csv`."
    )
if unit_metrics.empty:
    st.write("Sem meses válidos para avaliar nesta unidade.")
else:
    mape_by_year = (
        unit_metrics.assign(modelo=unit_metrics["modelo"].map(dados.MODEL_LABELS))
        .pivot_table(index="modelo", columns="ano", values="mape")
        .round(1)
    )
    st.dataframe(mape_by_year)

# Indicadores anuais e validade de cada ano
st.subheader("Indicadores por ano")
yearly = (
    unit.groupby("ano")
    .agg(
        meses_validos=("valido", "sum"),
        gwh=("kwh", "sum"),
        ucs=("ucs", "first"),
        pct_baixa_renda=("pct_baixa_renda", "first"),
        pct_gd=("pct_gd", "first"),
        taxa_ligacoes=("taxa_ligacoes", "first"),
        motivo=("motivo", "first"),
    )
    .assign(gwh=lambda table: (table["gwh"] / 1e6).round(1))
)
st.dataframe(yearly, column_config={"motivo": "motivo (se inválido)"})
