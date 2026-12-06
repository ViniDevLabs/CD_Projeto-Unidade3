"""Passo 3: modelagem, validação temporal (2022–2024) e teste cego (2025).

Ajusta os modelos de previsão mensal do consumo residencial (em kWh, baixa tensão) separadamente
para cada capital e para cada UF, usando o protocolo compartilhado em src/avaliacao.py:

- referencia_media:   DummyRegressor(strategy="mean") no histórico válido da unidade.
- referencia_sazonal: mesmo mês do último ano válido anterior (kwh_ref).
- m1:                 LinearRegression em log(kwh) ~ tendência (t) + mês do ano.
- m2:                 Pipeline(SimpleImputer(median), StandardScaler, Ridge(alpha)) em log(kwh)
                      com as variáveis do M1, log(kwh_ref) e os indicadores estruturais _ref.

Tratamento de preditores _ref ausentes no M2:
    Em vez de descartar linhas com algum indicador _ref vazio — o que eliminaria 23 de 74 pares
    unidade-ano elegíveis nas capitais (incluindo Palmas, Cuiabá e Manaus) e 16 de 75 nas UFs —,
    a imputação pela mediana é feita dentro do Pipeline do M2, ajustada estritamente no conjunto
    de treino de cada dobra (sem vazamento temporal). Com keep_empty_features=True, colunas 100%
    ausentes no treino de uma dobra recebem constante 0 e peso 0 na Ridge. Todos os quatro modelos
    são avaliados exatamente nos mesmos meses e pares unidade-ano elegíveis.

Execução:
    Validação (2022–2024) e coeficientes do M1 (até 2024), sem ler 2025:
        .venv/bin/python src/3_modelar.py

    Avaliação única do teste cego (2025), após fechar a escolha de alpha na validação:
        .venv/bin/python src/3_modelar.py --teste
"""

import argparse

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import avaliacao
import config

ALPHAS = (0.1, 1.0, 10.0, 100.0)
MODELOS = (*avaliacao.REFERENCIAS, "m1", "m2")

ARQ_METRICAS_VALIDACAO = config.PASTA_REPORTS / "metricas_validacao.csv"
ARQ_METRICAS_TESTE = config.PASTA_REPORTS / "metricas_teste.csv"
ARQ_PREVISOES = config.PASTA_REPORTS / "previsoes.csv"
ARQ_VALIDACAO_ALPHAS = config.PASTA_REPORTS / "validacao_alphas.csv"
ARQ_ALPHA_ESCOLHIDO = config.PASTA_REPORTS / "alpha_escolhido.csv"
ARQ_COEFICIENTES_M1 = config.PASTA_REPORTS / "coeficientes_m1.csv"

COLUNAS_METRICAS = [
    "nivel",
    "cod_ibge",
    "ano",
    "modelo",
    "mae_gwh",
    "rmse_gwh",
    "mape",
]
COLUNAS_PREVISOES = ["nivel", "cod_ibge", "ano", "mes", "modelo", "kwh_previsto"]


# =============================================================================
# Ajuste e previsão por unidade-ano
# =============================================================================
def criar_m2(alpha):
    """Pipeline do M2: imputação pela mediana, padronização e Ridge (tudo ajustado só no treino)."""
    return make_pipeline(
        SimpleImputer(strategy="median", keep_empty_features=True),
        StandardScaler(),
        Ridge(alpha=alpha),
    )


def ajustar_m1(treino):
    """Ajusta o M1 (OLS em log(kwh)) nos meses válidos do treino."""
    X_treino = avaliacao.atributos(treino)[avaliacao.COLUNAS_M1]
    y_treino = np.log(treino["kwh"].to_numpy(dtype=float))
    return LinearRegression().fit(X_treino, y_treino)


def prever_m1(treino, teste):
    """Treina o M1 no passado e prevê o kWh na escala original (exp)."""
    modelo = ajustar_m1(treino)
    X_teste = avaliacao.atributos(teste)[avaliacao.COLUNAS_M1]
    return pd.Series(np.exp(modelo.predict(X_teste)), index=teste.index)


def prever_m2(treino, teste, alpha):
    """Treina o pipeline do M2 no passado e prevê o kWh na escala original (exp)."""
    X_treino = avaliacao.atributos(treino)[avaliacao.COLUNAS_M2]
    y_treino = np.log(treino["kwh"].to_numpy(dtype=float))
    X_teste = avaliacao.atributos(teste)[avaliacao.COLUNAS_M2]
    modelo = criar_m2(alpha).fit(X_treino, y_treino)
    return pd.Series(np.exp(modelo.predict(X_teste)), index=teste.index)


def dobras_elegiveis(serie, anos):
    """Gera (cod_ibge, ano, treino, teste) para cada par unidade-ano que cumpre o protocolo."""
    for cod_ibge, unidade in serie.groupby("cod_ibge", sort=True):
        for ano in anos:
            treino, teste = avaliacao.dividir(unidade, ano)
            teste = teste[teste["kwh_ref"].notna()]
            if len(treino) < avaliacao.MIN_MESES_TREINO or teste.empty:
                continue
            yield cod_ibge, ano, treino, teste


def registrar_metricas(nivel, cod_ibge, ano, modelo, real, previsto):
    """Monta um registro padronizado de métricas para um par unidade-ano-modelo."""
    return {
        "nivel": nivel,
        "cod_ibge": cod_ibge,
        "ano": int(ano),
        "modelo": modelo,
        **avaliacao.metricas(real, previsto),
    }


def registrar_previsoes(nivel, cod_ibge, teste, modelo, previsto):
    """Monta os registros mensais de previsão no formato longo esperado pelo app."""
    return [
        {
            "nivel": nivel,
            "cod_ibge": cod_ibge,
            "ano": int(ano),
            "mes": int(mes),
            "modelo": modelo,
            "kwh_previsto": float(valor),
        }
        for ano, mes, valor in zip(
            teste["ano"], teste["mes"], previsto, strict=True
        )
    ]


# =============================================================================
# Validação temporal (2022–2024) e escolha de alpha
# =============================================================================
def selecionar_alpha(nivel, serie):
    """Avalia cada alpha em ALPHAS na validação do nível e devolve a tabela e o escolhido."""
    registros = []
    for alpha in ALPHAS:
        erros = []
        for _, _, treino, teste in dobras_elegiveis(serie, avaliacao.ANOS_VALIDACAO):
            previsto = prever_m2(treino, teste, alpha)
            erros.append(avaliacao.metricas(teste["kwh"], previsto))
        tabela_erros = pd.DataFrame(erros)
        registros.append(
            {
                "nivel": nivel,
                "alpha": float(alpha),
                "mape_mediano": tabela_erros["mape"].median(),
                "mae_mediano_gwh": tabela_erros["mae_gwh"].median(),
                "rmse_mediano_gwh": tabela_erros["rmse_gwh"].median(),
                "n_unidades_ano": len(tabela_erros),
            }
        )
    resumo = pd.DataFrame(registros)
    # Menor MAPE mediano; em empate numérico exato, prefere o maior alpha (mais regularizado)
    melhor = resumo.sort_values(
        ["mape_mediano", "alpha"], ascending=[True, False]
    ).iloc[0]
    escolhido = {
        "nivel": nivel,
        "alpha": float(melhor["alpha"]),
        "mape_mediano_validacao": float(melhor["mape_mediano"]),
        "n_unidades_ano": int(melhor["n_unidades_ano"]),
    }
    return resumo, escolhido


def avaliar_nivel(nivel, serie, anos, alpha):
    """Avalia referências, M1 e M2 (com o alpha fixo) nos anos informados."""
    metricas_linhas = []
    previsoes_linhas = []
    for cod_ibge, ano, treino, teste in dobras_elegiveis(serie, anos):
        refs = avaliacao.prever_referencias(treino, teste)
        previsoes = {
            "referencia_media": refs["referencia_media"],
            "referencia_sazonal": refs["referencia_sazonal"],
            "m1": prever_m1(treino, teste),
            "m2": prever_m2(treino, teste, alpha),
        }
        for modelo in MODELOS:
            previsto = previsoes[modelo]
            metricas_linhas.append(
                registrar_metricas(nivel, cod_ibge, ano, modelo, teste["kwh"], previsto)
            )
            previsoes_linhas.extend(
                registrar_previsoes(nivel, cod_ibge, teste, modelo, previsto)
            )
    return pd.DataFrame(metricas_linhas), pd.DataFrame(previsoes_linhas)


# =============================================================================
# Coeficientes interpretáveis do M1 (treino completo até 2024)
# =============================================================================
def extrair_coeficientes_m1(nivel, serie):
    """Ajusta o M1 em todos os meses válidos de treino (até 2024) para todas as unidades."""
    assert serie["ano"].max() < config.ANO_TESTE
    linhas = []
    for cod_ibge, unidade in serie.groupby("cod_ibge", sort=True):
        validas = unidade[unidade["valido"]]
        assert len(validas) >= avaliacao.MIN_MESES_TREINO, (
            f"{nivel} {cod_ibge} tem só {len(validas)} meses válidos até 2024"
        )
        modelo = ajustar_m1(validas)
        coefs = dict(zip(avaliacao.COLUNAS_M1, modelo.coef_, strict=True))
        registro = {
            "nivel": nivel,
            "cod_ibge": cod_ibge,
            "nome": unidade["nome"].iloc[0],
            "uf": unidade["uf"].iloc[0],
            "regiao": unidade["regiao"].iloc[0],
            "n_meses_treino": len(validas),
            "intercepto": float(modelo.intercept_),
            "coef_t": float(coefs["t"]),
            "crescimento_anual_pct": float(100 * (np.exp(12 * coefs["t"]) - 1)),
        }
        for mes in range(2, 13):
            coef = float(coefs[f"mes_{mes}"])
            registro[f"coef_mes_{mes}"] = coef
            registro[f"sazonalidade_mes_{mes}_pct"] = float(100 * (np.exp(coef) - 1))
        linhas.append(registro)
    return pd.DataFrame(linhas)


# =============================================================================
# Formatação determinística e persistência
# =============================================================================
def padronizar_metricas(tabela):
    """Ordena e arredonda a tabela de métricas para garantir saídas determinísticas."""
    ordenada = tabela[COLUNAS_METRICAS].sort_values(
        ["nivel", "cod_ibge", "ano", "modelo"], ignore_index=True
    )
    return ordenada.assign(
        mae_gwh=ordenada["mae_gwh"].round(6),
        rmse_gwh=ordenada["rmse_gwh"].round(6),
        mape=ordenada["mape"].round(4),
    )


def padronizar_previsoes(tabela):
    """Ordena cronologicamente e arredonda as previsões no contrato do app."""
    ordenada = tabela[COLUNAS_PREVISOES].sort_values(
        ["nivel", "cod_ibge", "modelo", "ano", "mes"], ignore_index=True
    )
    return ordenada.assign(kwh_previsto=ordenada["kwh_previsto"].round(2))


def padronizar_coeficientes_m1(tabela):
    """Ordena e arredonda os coeficientes do M1."""
    ordenada = tabela.sort_values(["nivel", "cod_ibge"], ignore_index=True)
    colunas_pct = ["crescimento_anual_pct"] + [
        f"sazonalidade_mes_{mes}_pct" for mes in range(2, 13)
    ]
    colunas_coef = ["intercepto", "coef_t"] + [
        f"coef_mes_{mes}" for mes in range(2, 13)
    ]
    for coluna in colunas_coef:
        ordenada[coluna] = ordenada[coluna].round(6)
    for coluna in colunas_pct:
        ordenada[coluna] = ordenada[coluna].round(4)
    return ordenada


# =============================================================================
# Modos de execução: validação (padrão) e teste cego (--teste)
# =============================================================================
def rodar_validacao():
    """Executa apenas a validação (2022–2024) e os coeficientes do M1, sem ler 2025."""
    tabelas_alphas = []
    escolhidos = []
    metricas_partes = []
    previsoes_partes = []
    coefs_partes = []

    for nivel in avaliacao.NIVEIS:
        serie = avaliacao.carregar(nivel, incluir_teste=False)
        assert serie["ano"].max() < config.ANO_TESTE

        resumo_alpha, escolhido = selecionar_alpha(nivel, serie)
        tabelas_alphas.append(resumo_alpha)
        escolhidos.append(escolhido)

        metricas, previsoes = avaliar_nivel(
            nivel, serie, avaliacao.ANOS_VALIDACAO, escolhido["alpha"]
        )
        metricas_partes.append(metricas)
        previsoes_partes.append(previsoes)
        coefs_partes.append(extrair_coeficientes_m1(nivel, serie))

    validacao_alphas = (
        pd.concat(tabelas_alphas, ignore_index=True)
        .sort_values(["nivel", "alpha"], ignore_index=True)
        .assign(
            mape_mediano=lambda df: df["mape_mediano"].round(4),
            mae_mediano_gwh=lambda df: df["mae_mediano_gwh"].round(6),
            rmse_mediano_gwh=lambda df: df["rmse_mediano_gwh"].round(6),
        )
    )
    alpha_escolhido = (
        pd.DataFrame(escolhidos)
        .sort_values("nivel", ignore_index=True)
        .assign(
            mape_mediano_validacao=lambda df: df["mape_mediano_validacao"].round(4)
        )
    )
    metricas_validacao = padronizar_metricas(
        pd.concat(metricas_partes, ignore_index=True)
    )
    previsoes_validacao = padronizar_previsoes(
        pd.concat(previsoes_partes, ignore_index=True)
    )
    coeficientes_m1 = padronizar_coeficientes_m1(
        pd.concat(coefs_partes, ignore_index=True)
    )

    config.salvar_csv(validacao_alphas, ARQ_VALIDACAO_ALPHAS)
    config.salvar_csv(alpha_escolhido, ARQ_ALPHA_ESCOLHIDO)
    config.salvar_csv(metricas_validacao, ARQ_METRICAS_VALIDACAO)
    config.salvar_csv(previsoes_validacao, ARQ_PREVISOES)
    config.salvar_csv(coeficientes_m1, ARQ_COEFICIENTES_M1)

    print("Validação temporal (2022–2024) concluída (sem leitura de 2025):")
    for row in alpha_escolhido.itertuples():
        print(
            f"   {row.nivel}: alpha={row.alpha:g} "
            f"(MAPE mediano M2={config.br(row.mape_mediano_validacao, 2)}%, "
            f"{row.n_unidades_ano} pares unidade-ano)"
        )
    resumo = (
        metricas_validacao.groupby(["nivel", "modelo"])["mape"]
        .median()
        .unstack("modelo")[list(MODELOS)]
        .round(2)
    )
    print("\nMAPE mediano na validação (%):")
    print(resumo.to_string())
    print()
    for caminho in (
        ARQ_VALIDACAO_ALPHAS,
        ARQ_ALPHA_ESCOLHIDO,
        ARQ_METRICAS_VALIDACAO,
        ARQ_PREVISOES,
        ARQ_COEFICIENTES_M1,
    ):
        print(f"   gravado: {caminho.relative_to(config.RAIZ)}")


def rodar_teste():
    """Avalia o teste cego (2025) uma única vez usando o alpha travado na validação."""
    for obrigatorio in (ARQ_ALPHA_ESCOLHIDO, ARQ_PREVISOES):
        if not obrigatorio.exists():
            raise RuntimeError(
                f"arquivo {obrigatorio.relative_to(config.RAIZ)} não encontrado; "
                "execute primeiro src/3_modelar.py (validação) antes de usar --teste"
            )

    alphas = config.ler_csv(ARQ_ALPHA_ESCOLHIDO).set_index("nivel")["alpha"].to_dict()
    metricas_partes = []
    previsoes_partes = []

    for nivel in avaliacao.NIVEIS:
        serie = avaliacao.carregar(nivel, incluir_teste=True)
        metricas, previsoes = avaliar_nivel(
            nivel, serie, (config.ANO_TESTE,), float(alphas[nivel])
        )
        assert metricas["cod_ibge"].nunique() == 27, (
            f"esperadas 27 unidades em {nivel} no teste de {config.ANO_TESTE}"
        )
        metricas_partes.append(metricas)
        previsoes_partes.append(previsoes)

    metricas_teste = padronizar_metricas(pd.concat(metricas_partes, ignore_index=True))
    previsoes_anteriores = config.ler_csv(ARQ_PREVISOES, dtype={"cod_ibge": str})
    previsoes_validacao = previsoes_anteriores[
        previsoes_anteriores["ano"] < config.ANO_TESTE
    ]
    previsoes_completas = padronizar_previsoes(
        pd.concat([previsoes_validacao, *previsoes_partes], ignore_index=True)
    )

    config.salvar_csv(metricas_teste, ARQ_METRICAS_TESTE)
    config.salvar_csv(previsoes_completas, ARQ_PREVISOES)

    print(f"Teste cego ({config.ANO_TESTE}) avaliado com alpha travado da validação:")
    resumo = (
        metricas_teste.groupby(["nivel", "modelo"])["mape"]
        .median()
        .unstack("modelo")[list(MODELOS)]
        .round(2)
    )
    print(resumo.to_string())
    print()
    for caminho in (ARQ_METRICAS_TESTE, ARQ_PREVISOES):
        print(f"   gravado: {caminho.relative_to(config.RAIZ)}")


def main():
    config.configurar_saida()
    parser = argparse.ArgumentParser(
        description="Modelagem, validação temporal (2022–2024) e teste cego (2025)."
    )
    parser.add_argument(
        "--teste",
        action="store_true",
        help="avalia o teste cego (2025) uma única vez com o alpha travado na validação",
    )
    args = parser.parse_args()
    if args.teste:
        rodar_teste()
    else:
        rodar_validacao()


if __name__ == "__main__":
    main()
