"""Página "Comparação": ranking do erro (validação ou teste cego) e capital × UF."""

import matplotlib.pyplot as plt
import streamlit as st

import dados

st.title("Comparação entre unidades")
metrics, preview = dados.validation_metrics()
if preview:
    st.info(
        "Prévia com a referência sazonal (o mesmo mês do último ano válido), calculada no app a "
        "partir das séries. Quando a modelagem gerar `reports/metricas_validacao.csv`, esta página "
        "passa a comparar os modelos."
    )

VALIDATION = f"Validação ({dados.VALIDATION_YEARS[0]} a {dados.VALIDATION_YEARS[-1]})"
TEST = "Teste cego (2025)"
test = dados.test_metrics()
period = VALIDATION
if test is not None and not preview:
    period = st.radio("Período", [VALIDATION, TEST], horizontal=True)
    if period == TEST:
        metrics = test

models = [model for model in dados.MODEL_LABELS if model in set(metrics["modelo"])]
model = st.selectbox(
    "Modelo", models, format_func=lambda name: dados.MODEL_LABELS[name]
)
level = st.radio("Nível", list(dados.SERIES_FILES), horizontal=True)

# MAPE mediano de cada unidade no período escolhido
median_mape = (
    metrics[
        (metrics["modelo"] == model) & (metrics["nivel"] == dados.LEVEL_CODES[level])
    ]
    .groupby("cod_ibge", as_index=False)["mape"]
    .median()
    .merge(dados.unit_names(level), on="cod_ibge")
    .sort_values("mape")
)
st.subheader(f"MAPE por unidade (%), {period.lower()}")
fig, ax = plt.subplots(figsize=(10, 7))
ax.barh(median_mape["nome"], median_mape["mape"], color="#1F4E79")
ax.invert_yaxis()
ax.set(
    xlabel="MAPE mediano dos anos (%)" if period == VALIDATION else "MAPE (%)",
    ylabel="",
)
ax.spines[["top", "right"]].set_visible(False)
st.pyplot(fig)
overall = f"{median_mape['mape'].median():.1f}".replace(".", ",")
st.caption(
    f"Mediana entre as {'capitais' if level == 'Capitais' else 'UFs'}: {overall}%. "
    + (
        "Unidades com histórico curto (Norte e Amapá) podem não ter os três anos."
        if period == VALIDATION
        else "Todas as unidades são avaliadas em 2025."
    )
)

# Capital × UF: cada ponto é uma UF; abaixo da diagonal, a capital erra menos que a UF
st.subheader("Capital × UF")
pairs = (
    metrics[metrics["modelo"] == model]
    .groupby(["nivel", "cod_ibge"], as_index=False)["mape"]
    .median()
    .assign(uf=lambda table: table["cod_ibge"].map(dados.uf_by_code()))
    .pivot_table(index="uf", columns="nivel", values="mape")
    .dropna()
    .drop(index="DF", errors="ignore")
)
fig, ax = plt.subplots(figsize=(6, 6))
ax.scatter(pairs["ufs"], pairs["capitais"], color="#1F4E79")
for uf, row in pairs.iterrows():
    ax.annotate(uf, (row["ufs"], row["capitais"]), fontsize=8, color="#333333")
limit = pairs.max().max() * 1.1
ax.plot([0, limit], [0, limit], color="#DDDDDD", linestyle="--")
ax.set(
    xlabel="MAPE da UF (%)",
    ylabel="MAPE da capital (%)",
    xlim=(0, limit),
    ylim=(0, limit),
)
ax.spines[["top", "right"]].set_visible(False)
st.pyplot(fig, width="content")
st.caption(
    f"{(pairs['capitais'] < pairs['ufs']).sum()} de {len(pairs)} capitais erram menos que a "
    "própria UF. O DF fica de fora: Brasília é o DF inteiro."
)
