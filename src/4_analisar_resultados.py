"""Analisa as métricas e previsões publicadas, sem ajustar modelos ou gravar CSVs."""

from itertools import combinations

import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

import avaliacao
import config

MODELOS = {
    "m1": "M1",
    "m2": "M2",
    "referencia_sazonal": "Sazonal",
    "referencia_media": "Média histórica",
}
METRICAS = {"mae_gwh": "MAE (GWh)", "rmse_gwh": "RMSE (GWh)", "mape": "MAPE (%)"}
UNIDADE = ["nivel", "cod_ibge"]
CHAVE = [*UNIDADE, "ano", "modelo"]
ALFA = 0.05


def carregar_resultados():
    """Cruza as previsões com os dados observados e confere as métricas publicadas."""
    tipos = {"cod_ibge": str}
    validacao = config.ler_csv(
        config.PASTA_REPORTS / "metricas_validacao.csv", dtype=tipos
    )
    teste = config.ler_csv(config.PASTA_REPORTS / "metricas_teste.csv", dtype=tipos)
    if set(validacao["ano"]) != set(avaliacao.ANOS_VALIDACAO) or set(teste["ano"]) != {
        config.ANO_TESTE
    }:
        raise ValueError(
            "Os períodos dos CSVs não correspondem ao protocolo de avaliação."
        )
    metricas = pd.concat([validacao, teste], ignore_index=True)
    previsoes = config.ler_csv(config.PASTA_REPORTS / "previsoes.csv", dtype=tipos)
    colunas = ["cod_ibge", "ano", "mes", "kwh", "valido", "nome", "uf", "regiao"]
    series = pd.concat(
        [
            avaliacao.carregar(nivel, incluir_teste=True)[colunas].assign(nivel=nivel)
            for nivel in avaliacao.NIVEIS
        ],
        ignore_index=True,
    )
    mensal = previsoes.merge(
        series, on=[*UNIDADE, "ano", "mes"], how="left", validate="many_to_one"
    )
    if (
        mensal.duplicated([*CHAVE, "mes"]).any()
        or not mensal["valido"].eq(True).all()
        or not mensal["kwh"].gt(0).all()
        or not np.isfinite(mensal["kwh_previsto"]).all()
    ):
        raise ValueError("Há previsões duplicadas ou sem um par observado válido.")
    cobertura = mensal.groupby([*UNIDADE, "ano", "mes"])["modelo"].agg(set)
    if not cobertura.map(lambda modelos: modelos == set(MODELOS)).all():
        raise ValueError(
            "Os quatro modelos devem usar os mesmos meses em cada unidade-ano."
        )

    recalculadas = (
        pd.DataFrame(
            [
                dict(
                    zip(CHAVE, chave),
                    **avaliacao.metricas(grupo["kwh"], grupo["kwh_previsto"]),
                )
                for chave, grupo in mensal.groupby(CHAVE)
            ]
        )
        .set_index(CHAVE)
        .sort_index()
    )
    publicadas = metricas.set_index(CHAVE).sort_index()
    if not recalculadas.index.equals(publicadas.index):
        raise ValueError(
            "As chaves das métricas e das previsões publicadas são diferentes."
        )
    # As tolerâncias levam em conta o arredondamento das previsões para duas casas
    # em kWh e das métricas para seis casas em GWh e quatro em porcentagem.
    for metrica, tolerancia in zip(METRICAS, (0.000001, 0.000001, 0.0001)):
        if not np.allclose(
            recalculadas[metrica], publicadas[metrica], atol=tolerancia, rtol=0
        ):
            raise ValueError(f"A métrica {metrica} diverge das previsões publicadas.")

    cadastro = series[[*UNIDADE, "nome", "uf", "regiao"]].drop_duplicates()
    metricas = metricas.merge(cadastro, on=UNIDADE, validate="many_to_one")
    metricas["etapa"] = np.where(
        metricas["ano"].eq(config.ANO_TESTE), "Teste", "Validação"
    )
    mensal["erro_gwh"] = (mensal["kwh_previsto"] - mensal["kwh"]) / 1e6
    mensal["erro_pct"] = 100 * (mensal["kwh_previsto"] - mensal["kwh"]) / mensal["kwh"]
    return metricas, mensal


def resumir(metricas):
    """Calcula as medianas das métricas para cada modelo, nível e etapa."""
    return metricas.groupby(["etapa", "nivel", "modelo"])[list(METRICAS)].median()


def comparar_niveis(metricas):
    """Compara o MAPE de cada capital com o de sua UF no mesmo ano e modelo."""
    pares = metricas.pivot(
        index=["etapa", "uf", "ano", "modelo"], columns="nivel", values="mape"
    )
    pares = pares.dropna(subset=["capitais", "ufs"]).reset_index()
    pares["dif_pp"] = pares["ufs"] - pares["capitais"]
    return pares


def testes_pareados(metricas):
    """Aplica o Wilcoxon bilateral às diferenças pareadas de MAPE.

    Cada unidade contribui com a média das diferenças nos anos avaliados.
    """
    linhas = []
    for (etapa, nivel), grupo in metricas.groupby(["etapa", "nivel"]):
        mape = grupo.pivot(index=["cod_ibge", "ano"], columns="modelo", values="mape")
        for primeiro, segundo in combinations(MODELOS, 2):
            pares = mape[[primeiro, segundo]].dropna()
            diferencas = (
                (pares[primeiro] - pares[segundo]).groupby("cod_ibge").mean().round(8)
            )
            nao_nulas = diferencas[diferencas.ne(0)]
            if nao_nulas.empty:
                w, p, efeito = 0.0, 1.0, 0.0
            else:
                resultado = wilcoxon(
                    nao_nulas, alternative="two-sided", method="asymptotic"
                )
                w, p = resultado.statistic, resultado.pvalue
                efeito = abs(resultado.zstatistic) / np.sqrt(len(nao_nulas))
            linhas.append(
                {
                    "etapa": etapa,
                    "nivel": nivel,
                    "modelo_a": MODELOS[primeiro],
                    "modelo_b": MODELOS[segundo],
                    "n": len(diferencas),
                    "n_sem_zero": len(nao_nulas),
                    "mediana_dif_pp": diferencas.median(),
                    "w": w,
                    "p": p,
                    "r": efeito,
                }
            )
    testes = pd.DataFrame(linhas).sort_values(["etapa", "p"])
    # O ajuste de Holm controla a taxa de erro familiar por etapa, inclusive
    # quando há dependência entre os testes.
    testes["p_holm"] = testes.groupby("etapa")["p"].transform(
        lambda p: (p * np.arange(len(p), 0, -1)).cummax().clip(upper=1)
    )
    testes["rejeita_h0"] = testes["p_holm"].le(ALFA)
    return testes.sort_values(["etapa", "nivel"], ascending=[False, True]).reset_index(
        drop=True
    )


def main():
    metricas, mensal = carregar_resultados()
    print(
        f"Conferidos {len(metricas)} registros de métricas e {len(mensal)} previsões mensais."
    )
    print(resumir(metricas).rename(columns=METRICAS).round(3).to_string())
    print()
    print(testes_pareados(metricas).round(5).to_string(index=False))


if __name__ == "__main__":
    main()
