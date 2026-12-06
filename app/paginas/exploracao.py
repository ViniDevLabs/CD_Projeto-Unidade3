import matplotlib.pyplot as plt
import seaborn as sns
import streamlit as st

import dados

REGIONS = ["Norte", "Nordeste", "Centro-Oeste", "Sudeste", "Sul"]
REGION_COLORS = dict(zip(REGIONS, sns.color_palette("colorblind", len(REGIONS))))
MONTHS = [
    "jan",
    "fev",
    "mar",
    "abr",
    "mai",
    "jun",
    "jul",
    "ago",
    "set",
    "out",
    "nov",
    "dez",
]


def percent(value):
    return f"{value:.1f}%".replace(".", ",")


def training(level):
    series = dados.load_series(level)
    return series[series["conjunto"] == "treino"]


def seasonal_profile(series):
    valid = series[series["valido"]]
    keys = ["cod_ibge", "ano"]
    complete = valid[valid.groupby(keys)["kwh"].transform("size") == 12]
    year_mean = complete.groupby(keys)["kwh"].transform("mean")
    return complete.assign(pct=100 * (complete["kwh"] / year_mean - 1))


def annual_growth(series):
    annual = (
        series[series["valido"]]
        .groupby(["nome", "ano"])["kwh"]
        .agg(["sum", "size"])
        .query("size == 12")["sum"]
        .reset_index()
        .sort_values(["nome", "ano"])
    )
    by_unit = annual.groupby("nome")
    annual["crescimento"] = 100 * by_unit["sum"].pct_change(fill_method=None)
    consecutive = by_unit["ano"].diff() == 1
    return annual[consecutive & annual["crescimento"].notna()]


st.title("Exploração")
st.markdown(
    "O que as séries de treino (2017 a 2024) mostram sobre o consumo residencial e o que isso "
    "implica para a modelagem. O ano de teste (2025) não entra nesta página. A análise completa "
    "está no notebook `notebooks/02_exploracao.ipynb`."
)
level = st.radio("Nível", list(dados.SERIES_FILES), horizontal=True)
series = training(level)
profile = seasonal_profile(series)

st.subheader("Sazonalidade por região")
fig, ax = plt.subplots(figsize=(11, 4.5))
sns.lineplot(
    data=profile,
    x="mes",
    y="pct",
    hue="regiao",
    hue_order=REGIONS,
    palette=REGION_COLORS,
    estimator="median",
    errorbar=("pi", 50),
    ax=ax,
)
ax.axhline(0, color="#333333", linewidth=0.8)
ax.set(
    xlabel="Mês",
    ylabel="Diferença para a média do ano (%)",
    xticks=range(1, 13),
    xticklabels=MONTHS,
)
ax.legend(title="Região", frameon=False)
ax.spines[["top", "right"]].set_visible(False)
st.pyplot(fig)
st.caption(
    "Cada mês em % da média do próprio ano, só nos anos com os 12 meses válidos. A linha é a "
    "mediana das unidades da região; a faixa vai do 1º ao 3º quartil. O pico é em outubro no "
    "Norte e no Centro-Oeste, em março no Nordeste e no Sudeste e em janeiro no Sul: por isso "
    "cada unidade tem o seu modelo, com o mês do ano como preditor."
)

st.subheader("Perfil de cada unidade")
unit_profile = (
    profile.assign(
        regiao=profile["regiao"].astype("category").cat.set_categories(REGIONS)
    )
    .groupby(["regiao", "nome", "mes"], observed=True)["pct"]
    .median()
    .unstack("mes")
)
unit_profile.columns = MONTHS
fig, ax = plt.subplots(figsize=(10, 9))
sns.heatmap(
    unit_profile.droplevel("regiao"),
    cmap="RdBu_r",
    center=0,
    vmin=-20,
    vmax=20,
    annot=True,
    fmt=".0f",
    cbar_kws={"label": "Diferença para a média do ano (%)"},
    linewidths=0.5,
    ax=ax,
)
region_ends = unit_profile.groupby("regiao", observed=True).size().cumsum()
ax.hlines(region_ends.iloc[:-1], *ax.get_xlim(), color="#333333", linewidth=2)
ax.set(xlabel="Mês", ylabel="")
st.pyplot(fig, width="content")
st.caption(
    "Mediana de 2017 a 2024, agrupada por região (Norte, Nordeste, Centro-Oeste, Sudeste e Sul, "
    "de cima para baixo). Unidades da mesma região costumam ter o mesmo calendário, mas a "
    "amplitude varia muito: algumas oscilam mais de 20% em torno da média, outras menos de 5%."
)

st.subheader("Crescimento anual")
growth = annual_growth(series)
fig, ax = plt.subplots(figsize=(11, 4.5))
sns.boxplot(data=growth, x="ano", y="crescimento", color="#A1C9F4", ax=ax)
ax.axhline(0, color="#333333", linewidth=0.8)
ax.set(xlabel="Ano", ylabel="Crescimento sobre o ano anterior (%)")
ax.spines[["top", "right"]].set_visible(False)
st.pyplot(fig)
median_growth = growth.groupby("ano")["crescimento"].median()
before, after = median_growth.loc[:2022], median_growth.loc[2023:]
st.caption(
    f"Mediana de {percent(before.min())} a {percent(before.max())} ao ano até 2022 e de "
    f"{percent(after.min())} a {percent(after.max())} em 2023 e 2024. O crescimento acelera no "
    "fim do período, o que a tendência linear e a referência sazonal tendem a subestimar."
)

st.subheader("Quanto do consumo da UF fica na capital")
capitals, states = training("Capitais"), training("UFs")
share = (
    capitals[capitals["valido"]]
    .merge(
        states[states["valido"]][["uf", "data", "kwh"]],
        on=["uf", "data"],
        suffixes=("_capital", "_uf"),
    )
    .assign(fracao=lambda table: 100 * table["kwh_capital"] / table["kwh_uf"])
    .groupby(["regiao", "uf"], as_index=False)["fracao"]
    .median()
    .sort_values("fracao")
)
fig, ax = plt.subplots(figsize=(11, 4.5))
sns.barplot(
    data=share,
    x="uf",
    y="fracao",
    hue="regiao",
    hue_order=REGIONS,
    palette=REGION_COLORS,
    dodge=False,
    ax=ax,
)
ax.set(xlabel="UF", ylabel="Fração do consumo da UF (%)")
ax.legend(title="Região", frameon=False)
ax.spines[["top", "right"]].set_visible(False)
st.pyplot(fig)
st.caption(
    "Mediana de 2017 a 2024. No Norte, a capital tem de 61% a 84% do consumo do estado, e as duas "
    "séries quase coincidem; no Sul e no Sudeste, é uma fração pequena. Brasília é o DF inteiro."
)
