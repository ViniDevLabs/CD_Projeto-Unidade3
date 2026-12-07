"""Página "Visão geral": a pergunta, os dados, como ler as métricas e os resultados."""

import pandas as pd
import streamlit as st

import dados

st.title("Previsão do consumo residencial de energia")
st.markdown(
    """
Em dezembro de cada ano, é possível prever o consumo residencial de energia (kWh, baixa tensão) de
cada mês do ano seguinte? O projeto responde com regressões ajustadas **para cada uma das 27
capitais** e **para cada uma das 27 unidades da federação**, com dados públicos da ANEEL.

- **P1.** Dá para prever o consumo mensal de cada capital, 12 meses à frente, com o histórico dela?
- **P2.** E no nível de cada estado? A agregação deixa a previsão mais precisa?
- **P3.** Os indicadores da base (UCs ativas, % de baixa renda, % com geração distribuída e ligações
  novas) melhoram a previsão além do histórico?
"""
)

# Números principais dos dados preparados
capitals, states = dados.load_series("Capitais"), dados.load_series("UFs")
manifest = dados.load_csv(dados.ROOT / "data" / "interim" / "bdgd_arquivos_usados.csv")
training = capitals[capitals["conjunto"] == "treino"]
columns = st.columns(4)
columns[0].metric("Unidades", "27 capitais e 27 UFs")
columns[1].metric("Período", "2017 a 2025", help="108 meses; 2025 é o teste cego")
columns[2].metric(
    "Meses válidos de treino (capitais)",
    f"{training['valido'].sum():,} de {len(training):,}".replace(",", "."),
)
if manifest is not None:
    columns[3].metric(
        "Arquivos da BDGD lidos",
        f"{(manifest['status'] == 'ok').sum()} de {len(manifest)}",
    )

st.subheader("Dados")
st.markdown(
    """
A **Base de Dados Geográfica da Distribuidora (BDGD)** é o cadastro anual que cada distribuidora
envia à ANEEL. O projeto lê, de todas as distribuidoras de 2017 a 2025, as unidades consumidoras
residenciais de baixa tensão e soma o consumo faturado de cada mês por capital e por UF. Meses com
erro na fonte ficam marcados como inválidos, sem imputação (ver a página *Qualidade dos dados*).
"""
)

st.subheader("Como ler as métricas")
st.markdown(
    """
- **MAE (GWh):** erro absoluto médio da previsão mensal, na escala da unidade.
- **MAPE (%):** erro percentual médio; permite comparar unidades de tamanhos muito diferentes, como
  São Paulo e Palmas.
- **Referência sazonal:** prevê cada mês com o mesmo mês do último ano válido. Um modelo só ajuda
  se errar menos que ela.
- **Validação:** cada ano de 2022 a 2024 é previsto com os anos anteriores; o teste cego (2025) é
  avaliado uma única vez, no fim.
"""
)

validation, preview = dados.validation_metrics()
test = dados.test_metrics()
if preview or test is None:
    st.subheader("Situação dos resultados")
    expected = {
        "metricas_validacao.csv": "métricas de validação (2022 a 2024)",
        "previsoes.csv": "previsões mensais dos modelos",
        "metricas_teste.csv": "métricas do teste cego (2025)",
    }
    for file, description in expected.items():
        done = (dados.REPORTS / file).exists()
        st.markdown(f"- {'✅' if done else '⏳'} `reports/{file}`: {description}")
    st.caption(
        "Enquanto o teste não for avaliado, o app mostra só os dados de treino (até 2024)."
    )
else:
    # MAPE mediano de cada modelo, na validação e no teste cego, por nível
    st.subheader("Resultados")
    periods = {"Validação": validation, "Teste 2025": test}
    level_names = {code: level for level, code in dados.LEVEL_CODES.items()}
    results = (
        pd.concat([table.assign(periodo=period) for period, table in periods.items()])
        .assign(
            coluna=lambda table: (
                table["periodo"] + ", " + table["nivel"].map(level_names)
            )
        )
        .pivot_table(index="modelo", columns="coluna", values="mape", aggfunc="median")
        .reindex(
            index=list(dados.MODEL_LABELS),
            columns=[
                f"{period}, {level}"
                for period in periods
                for level in dados.LEVEL_CODES
            ],
        )
        .rename(index=dados.MODEL_LABELS)
        .rename_axis(index="Modelo", columns=None)
    )
    st.dataframe(
        results.style.highlight_min(axis=0, color="#A1C9F4").format(
            precision=2, decimal=","
        )
    )
    st.caption(
        "MAPE mediano (%) das unidades avaliadas em cada ano; o menor de cada coluna está em "
        "destaque. A validação cobre 2022 a 2024; o teste cego (2025) foi avaliado uma única vez, "
        "com o `alpha` da Ridge travado na validação. As comparações pareadas (Wilcoxon) estão "
        "no notebook 04."
    )
