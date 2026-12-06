import numpy as np
import pandas as pd
from sklearn.dummy import DummyRegressor
from sklearn.metrics import (
    mean_absolute_error,
    mean_absolute_percentage_error,
    root_mean_squared_error,
)

import config

ANOS_VALIDACAO = (2022, 2023, 2024)
MIN_MESES_TREINO = 36

NIVEIS = {"capitais": config.ARQ_SERIE_CAPITAIS, "ufs": config.ARQ_SERIE_UFS}
COLUNAS_MES = [f"mes_{mes}" for mes in range(2, 13)]
COLUNAS_REF = [
    "ucs_ativas_ref",
    "pct_baixa_renda_ref",
    "pct_gd_ref",
    "taxa_ligacoes_ref",
]
COLUNAS_M1 = ["t", *COLUNAS_MES]
COLUNAS_M2 = [*COLUNAS_M1, "log_kwh_ref", *COLUNAS_REF]
REFERENCIAS = ["referencia_media", "referencia_sazonal"]


def carregar(nivel, incluir_teste=False):
    serie = config.ler_csv(NIVEIS[nivel], dtype={"cod_ibge": str})
    if not incluir_teste:
        serie = serie[serie["conjunto"] == "treino"]
    return serie.reset_index(drop=True)


def atributos(df):
    tendencia = (df["ano"] - config.ANOS_BDGD[0]) * 12 + df["mes"] - 1
    meses = pd.get_dummies(
        pd.Categorical(df["mes"], categories=range(1, 13)),
        prefix="mes",
        dtype=float,
    ).drop(columns="mes_1")
    meses.index = df.index
    return pd.concat(
        [
            tendencia.rename("t"),
            meses,
            np.log(df["kwh_ref"]).rename("log_kwh_ref"),
            df[COLUNAS_REF],
        ],
        axis=1,
    )


def dividir(df_unidade, ano):
    assert df_unidade["cod_ibge"].nunique() <= 1
    validas = df_unidade[df_unidade["valido"]]
    treino = validas[validas["ano"] < ano]
    teste = validas[validas["ano"] == ano]
    assert treino.empty or teste.empty or treino["data"].max() < teste["data"].min()
    return treino, teste


def prever_referencias(treino, teste):
    media = DummyRegressor(strategy="mean").fit(treino[["ano"]], treino["kwh"])
    return pd.DataFrame(
        {
            "referencia_media": media.predict(teste[["ano"]]),
            "referencia_sazonal": teste["kwh_ref"],
        },
        index=teste.index,
    )


def metricas(real, previsto):
    assert len(real) > 0 and not np.any(pd.isna(previsto))
    return {
        "mae_gwh": mean_absolute_error(real, previsto) / 1e6,
        "rmse_gwh": root_mean_squared_error(real, previsto) / 1e6,
        "mape": 100 * mean_absolute_percentage_error(real, previsto),
    }


def avaliar_referencias(nivel, anos=ANOS_VALIDACAO):
    serie = carregar(nivel, incluir_teste=config.ANO_TESTE in anos)
    linhas = []
    for cod_ibge, unidade in serie.groupby("cod_ibge"):
        for ano in anos:
            treino, teste = dividir(unidade, ano)
            teste = teste[teste["kwh_ref"].notna()]
            if treino.empty or teste.empty:
                continue
            previsoes = prever_referencias(treino, teste)
            for modelo in REFERENCIAS:
                linhas.append(
                    {
                        "nivel": nivel,
                        "cod_ibge": cod_ibge,
                        "ano": ano,
                        "modelo": modelo,
                        **metricas(teste["kwh"], previsoes[modelo]),
                    }
                )
    return pd.DataFrame(linhas)
