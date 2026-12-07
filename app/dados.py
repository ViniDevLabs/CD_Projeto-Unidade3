"""Leitura dos arquivos do projeto (com cache) e informações comuns às páginas do app."""

from pathlib import Path

import pandas as pd
import streamlit as st
from sklearn.metrics import (
    mean_absolute_error,
    mean_absolute_percentage_error,
    root_mean_squared_error,
)

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"
REPORTS = ROOT / "reports"

# Nível como aparece na tela -> arquivo da série e valor da coluna `nivel` nos relatórios
SERIES_FILES = {"Capitais": "serie_capitais.csv", "UFs": "serie_ufs.csv"}
LEVEL_CODES = {"Capitais": "capitais", "UFs": "ufs"}
VALIDATION_YEARS = [2022, 2023, 2024]

# Valores da coluna `modelo` nas saídas da modelagem -> nome e cor nos gráficos
MODEL_LABELS = {
    "referencia_media": "Referência: média",
    "referencia_sazonal": "Referência sazonal",
    "m1": "M1: tendência e mês",
    "m2": "M2: M1 e indicadores",
}
MODEL_COLORS = {
    "referencia_media": "#DDDDDD",
    "referencia_sazonal": "#A1C9F4",
    "m1": "#333333",
    "m2": "#DD8452",
}


@st.cache_data
def load_series(level):
    """Série mensal de um nível, com a coluna `date` (dia 1 do mês) para os gráficos."""
    series = pd.read_csv(PROCESSED / SERIES_FILES[level], dtype={"cod_ibge": str})
    return series.assign(date=pd.to_datetime(series["data"]))


@st.cache_data
def load_csv(path):
    """CSV de data/ ou reports/, ou None enquanto ele ainda não foi gerado."""
    return pd.read_csv(path, dtype={"cod_ibge": str}) if path.exists() else None


def test_released():
    """O teste cego (2025) só aparece no app depois de avaliado (reports/metricas_teste.csv)."""
    return (REPORTS / "metricas_teste.csv").exists()


def visible(series):
    """Esconde o ano de teste enquanto ele não foi avaliado."""
    return series if test_released() else series[series["conjunto"] == "treino"]


@st.cache_data
def seasonal_reference_metrics():
    """Prévia das métricas de validação: só a referência sazonal (`kwh_ref`), nos dois níveis.

    Serve até a modelagem gerar reports/metricas_validacao.csv, que tem o mesmo formato.
    """
    rows = []
    for level, code in LEVEL_CODES.items():
        series = load_series(level)
        usable = series[
            series["valido"]
            & series["kwh_ref"].notna()
            & series["ano"].isin(VALIDATION_YEARS)
        ]
        for (cod_ibge, year), table in usable.groupby(["cod_ibge", "ano"]):
            real, reference = table["kwh"], table["kwh_ref"]
            rows.append(
                {
                    "nivel": code,
                    "cod_ibge": cod_ibge,
                    "ano": year,
                    "modelo": "referencia_sazonal",
                    "mae_gwh": mean_absolute_error(real, reference) / 1e6,
                    "rmse_gwh": root_mean_squared_error(real, reference) / 1e6,
                    "mape": 100 * mean_absolute_percentage_error(real, reference),
                }
            )
    return pd.DataFrame(rows)


def validation_metrics():
    """Métricas de validação da modelagem ou, enquanto não existem, a prévia da referência sazonal.

    Devolve a tabela e se ela é a prévia.
    """
    metrics = load_csv(REPORTS / "metricas_validacao.csv")
    if metrics is None:
        return seasonal_reference_metrics(), True
    return metrics, False


def test_metrics():
    """Métricas do teste cego (2025), no mesmo formato, ou None enquanto ele não foi avaliado."""
    return load_csv(REPORTS / "metricas_teste.csv")


def unit_names(level):
    """Código IBGE, nome e UF de cada unidade do nível (para juntar às métricas)."""
    return load_series(level)[["cod_ibge", "nome", "uf"]].drop_duplicates()


def uf_by_code():
    """UF de cada código IBGE, de capital (7 dígitos) ou de UF (2 dígitos)."""
    return pd.concat([unit_names(level) for level in SERIES_FILES]).set_index(
        "cod_ibge"
    )["uf"]
