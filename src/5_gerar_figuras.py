"""Passo 5: figuras usadas nos slides, gravadas em figures/.

Lê só as séries preparadas (data/processed/) e as saídas da modelagem (reports/); não ajusta modelos.
Cada figura tem o tamanho, em polegadas, do espaço que ocupa no slide, para que as fontes saiam no
tamanho certo na projeção. Os PNG são determinísticos (sem data nem versão nos metadados).

Figuras:
    limpeza_exemplo.png       consumo anual de três capitais, com os anos invalidados pelas regras
    sazonalidade_regioes.png  perfil sazonal mediano das capitais por região (anos de treino)
    validacao_por_ano.png     MAPE mediano por ano de validação e modelo, capitais e UFs
    validacao_teste.png       MAPE mediano na validação (2022 a 2024) e no teste cego (2025)
    erros_2025.png            consumo real e previsões de 2025 em Macapá e em Porto Alegre

Execução:
    .venv/bin/python src/5_gerar_figuras.py
"""

import matplotlib.pyplot as plt

import avaliacao
import config

AZUL, AZUL_CLARO, LARANJA, CINZA, GRAFITE = (
    "#1F4E79",
    "#A1C9F4",
    "#DD8452",
    "#DDDDDD",
    "#333333",
)
MESES = [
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
REGIOES = ["Norte", "Nordeste", "Centro-Oeste", "Sudeste", "Sul"]
NIVEIS = {"capitais": "Capitais", "ufs": "UFs"}
MODELOS = {
    "referencia_sazonal": ("Referência sazonal", AZUL_CLARO),
    "m1": ("M1: tendência e mês", AZUL),
    "m2": ("M2: M1 e indicadores", LARANJA),
}
MOTIVOS = {
    "erro_na_fonte": "erro na fonte",
    "ano_repetido": "ano repetido",
    "sem_arquivo": "sem arquivo",
}

plt.rcParams.update(
    {
        "font.size": 14,
        "axes.titlesize": 15,
        "axes.titleweight": "bold",
        "axes.labelsize": 14,
        "xtick.labelsize": 13,
        "ytick.labelsize": 13,
        "legend.fontsize": 13,
        "axes.edgecolor": GRAFITE,
        "axes.labelcolor": GRAFITE,
        "text.color": GRAFITE,
        "xtick.color": GRAFITE,
        "ytick.color": GRAFITE,
        "axes.spines.top": False,
        "axes.spines.right": False,
    }
)


def br(numero, casas=1):
    return f"{numero:.{casas}f}".replace(".", ",")


def salvar(fig, nome):
    config.PASTA_FIGURAS.mkdir(exist_ok=True)
    caminho = config.PASTA_FIGURAS / nome
    fig.savefig(caminho, dpi=200, metadata={"Software": None})
    plt.close(fig)
    print(f"   gravado: {caminho.relative_to(config.RAIZ)}")


def carregar_metricas():
    tipos = {"cod_ibge": str}
    validacao = config.ler_csv(
        config.PASTA_REPORTS / "metricas_validacao.csv", dtype=tipos
    )
    teste = config.ler_csv(config.PASTA_REPORTS / "metricas_teste.csv", dtype=tipos)
    return validacao, teste


def figura_limpeza(capitais):
    """Consumo anual (GWh) até 2024, com o ano invalidado em laranja e o motivo no subtítulo."""
    casos = {
        "Teresina": "2018: 1/15 do consumo\n(erro na fonte)",
        "Manaus": "2019: achado na inspeção\n(erro na fonte)",
        "Porto Velho": "2022 igual a 2021\n(ano repetido)",
    }
    treino = capitais[(capitais["conjunto"] == "treino") & (capitais["kwh_bruto"] > 0)]
    fig, eixos = plt.subplots(1, 3, figsize=(11.9, 3.4), layout="constrained")
    for eixo, (nome, subtitulo) in zip(eixos, casos.items(), strict=True):
        anual = (
            treino[treino["nome"] == nome]
            .groupby("ano")
            .agg(gwh=("kwh_bruto", "sum"), valido=("valido", "any"))
            .assign(gwh=lambda tabela: tabela["gwh"] / 1e6)
        )
        cores = [AZUL if valido else LARANJA for valido in anual["valido"]]
        eixo.bar(anual.index, anual["gwh"], color=cores, width=0.7)
        eixo.set_title(nome, loc="left")
        eixo.text(
            0.03,
            0.97,
            subtitulo,
            transform=eixo.transAxes,
            color=LARANJA,
            fontsize=12,
            fontweight="bold",
            va="top",
            linespacing=1.15,
        )
        eixo.set_ylim(0, anual["gwh"].max() * 1.6)
        eixo.set_xticks(anual.index, [f"{ano % 100:02d}" for ano in anual.index])
        eixo.set_xlabel("ano (20xx)")
    eixos[0].set_ylabel("GWh no ano")
    salvar(fig, "limpeza_exemplo.png")


def figura_sazonalidade(capitais):
    """Mês em % da média do próprio ano (anos de treino completos); mediana das capitais da região."""
    validas = capitais[(capitais["conjunto"] == "treino") & capitais["valido"]]
    completos = validas.groupby(["cod_ibge", "ano"])["kwh"].transform("size") == 12
    perfil = (
        validas[completos]
        .assign(
            pct=lambda tabela: (
                100
                * (
                    tabela["kwh"]
                    / tabela.groupby(["cod_ibge", "ano"])["kwh"].transform("mean")
                    - 1
                )
            )
        )
        .groupby(["regiao", "mes"])["pct"]
        .median()
        .unstack("regiao")[REGIOES]
    )
    destaques = {"Norte": LARANJA, "Sul": AZUL}
    fig, eixo = plt.subplots(figsize=(8.2, 4.9), layout="constrained")
    eixo.axhline(0, color=GRAFITE, linewidth=0.8)
    for regiao in REGIOES:
        cor = destaques.get(regiao, CINZA)
        largura = 3.2 if regiao in destaques else 2.0
        eixo.plot(
            perfil.index, perfil[regiao], color=cor, linewidth=largura, marker="o", ms=4
        )
    for regiao, cor in destaques.items():
        pico = perfil[regiao].idxmax()
        eixo.annotate(
            f"{regiao}: pico em {MESES[pico - 1]}",
            (pico, perfil.loc[pico, regiao]),
            xytext=(8, 10),
            textcoords="offset points",
            ha="left" if pico <= 2 else "center",
            color=cor,
            fontsize=14,
            fontweight="bold",
        )
    eixo.text(
        12.2,
        perfil.loc[12, "Sudeste"],
        "outras\nregiões",
        color="#999999",
        fontsize=12,
        va="center",
    )
    eixo.set_xticks(range(1, 13), MESES)
    eixo.set_xlim(0.6, 13.2)
    eixo.set_ylim(perfil.min().min() - 3, perfil.max().max() + 6)
    eixo.set_ylabel("diferença para a média do ano (%)")
    eixo.set_title(
        "Capitais, 2017 a 2024: perfil sazonal mediano por região", loc="left"
    )
    salvar(fig, "sazonalidade_regioes.png")


def figura_validacao_por_ano(validacao):
    """MAPE mediano por ano de validação, sem a referência média (de 9 a 22%, fora da escala)."""
    mediana = (
        validacao.groupby(["nivel", "ano", "modelo"])["mape"].median().unstack("modelo")
    )
    fig, eixos = plt.subplots(
        1, 2, figsize=(11.9, 3.7), layout="constrained", sharey=True
    )
    for eixo, (nivel, titulo) in zip(eixos, NIVEIS.items(), strict=True):
        tabela = mediana.loc[nivel]
        # Rótulos no fim de cada linha, afastados quando os valores ficam próximos
        alturas = {}
        for modelo, valor in tabela.iloc[-1][list(MODELOS)].sort_values().items():
            alturas[modelo] = max(valor, max(alturas.values(), default=-1) + 0.7)
        for modelo, (rotulo, cor) in MODELOS.items():
            eixo.plot(
                tabela.index, tabela[modelo], color=cor, linewidth=3, marker="o", ms=7
            )
            eixo.annotate(
                rotulo.split(":")[0],
                (tabela.index[-1], tabela[modelo].iloc[-1]),
                xytext=(tabela.index[-1] + 0.08, alturas[modelo]),
                textcoords="data",
                va="center",
                color=cor if cor != AZUL_CLARO else "#4A86C5",
                fontsize=13,
                fontweight="bold",
            )
        eixo.set_title(titulo, loc="left")
        eixo.set_xticks(list(avaliacao.ANOS_VALIDACAO))
        eixo.set_xlim(2021.8, 2024.75)
        eixo.set_xlabel("ano previsto")
    eixos[0].set_ylabel("MAPE mediano (%)")
    eixos[0].set_ylim(0, None)
    salvar(fig, "validacao_por_ano.png")


def figura_validacao_teste(validacao, teste):
    """MAPE mediano por modelo: validação (2022 a 2024) contra o teste cego (2025)."""
    periodos = {
        "Validação 2022 a 2024": (validacao, AZUL_CLARO),
        "Teste 2025": (teste, AZUL),
    }
    fig, eixos = plt.subplots(
        1, 2, figsize=(7.6, 4.9), layout="constrained", sharey=True
    )
    largura = 0.38
    for eixo, (nivel, titulo) in zip(eixos, NIVEIS.items(), strict=True):
        for deslocamento, (periodo, (tabela, cor)) in zip(
            (-largura / 2, largura / 2), periodos.items(), strict=True
        ):
            mediana = (
                tabela[tabela["nivel"] == nivel]
                .groupby("modelo")["mape"]
                .median()[list(MODELOS)]
            )
            posicoes = [indice + deslocamento for indice in range(len(MODELOS))]
            barras = eixo.bar(
                posicoes, mediana, width=largura, color=cor, label=periodo
            )
            eixo.bar_label(
                barras, [br(valor) for valor in mediana], padding=2, fontsize=11
            )
        eixo.set_xticks(range(len(MODELOS)), ["Sazonal", "M1", "M2"])
        eixo.set_title(titulo, loc="left")
    eixos[0].set_ylabel("MAPE mediano (%)")
    eixos[0].set_ylim(0, 11.5)
    eixos[1].legend(frameon=False, loc="upper left", fontsize=12)
    salvar(fig, "validacao_teste.png")


def figura_erros_2025(capitais):
    """Consumo mensal de 2023 a 2025 e as previsões de 2025 (M1 e referência sazonal)."""
    previsoes = config.ler_csv(
        config.PASTA_REPORTS / "previsoes.csv", dtype={"cod_ibge": str}
    )
    unidades = ["Macapá", "Porto Alegre"]
    fig, eixos = plt.subplots(1, 2, figsize=(11.9, 3.9), layout="constrained")
    for eixo, nome in zip(eixos, unidades, strict=True):
        serie = capitais[(capitais["nome"] == nome) & (capitais["ano"] >= 2023)]
        cod_ibge = serie["cod_ibge"].iloc[0]
        meses = (serie["ano"] - 2023) * 12 + serie["mes"]
        eixo.axvspan(24.5, 36.5, color="#F2F2F2", zorder=0)
        eixo.plot(
            meses,
            serie["kwh"] / 1e6,
            color=GRAFITE,
            linewidth=2.6,
            label="consumo real",
        )
        previstos = previsoes[
            (previsoes["nivel"] == "capitais")
            & (previsoes["cod_ibge"] == cod_ibge)
            & (previsoes["ano"] == config.ANO_TESTE)
        ]
        for modelo in ("m1", "referencia_sazonal"):
            rotulo, cor = MODELOS[modelo]
            linha = previstos[previstos["modelo"] == modelo].sort_values("mes")
            eixo.plot(
                24 + linha["mes"],
                linha["kwh_previsto"] / 1e6,
                color=cor,
                linewidth=2.8,
                linestyle="--",
                label=rotulo,
            )
        eixo.set_xticks(
            [1, 7, 13, 19, 25, 31],
            ["jan/23", "jul/23", "jan/24", "jul/24", "jan/25", "jul/25"],
        )
        eixo.text(
            30.5,
            0.02,
            "teste 2025",
            transform=eixo.get_xaxis_transform(),
            ha="center",
            color="#888888",
            fontsize=12,
        )
        eixo.set_title(nome, loc="left")
        eixo.set_ylim(0, None)
    eixos[0].set_ylabel("GWh no mês")
    eixos[0].legend(frameon=False, loc="lower left", fontsize=12)
    salvar(fig, "erros_2025.png")


def main():
    config.configurar_saida()
    capitais = avaliacao.carregar("capitais", incluir_teste=True)
    validacao, teste = carregar_metricas()
    print("Figuras dos slides:")
    figura_limpeza(capitais)
    figura_sazonalidade(capitais)
    figura_validacao_por_ano(validacao)
    figura_validacao_teste(validacao, teste)
    figura_erros_2025(capitais)


if __name__ == "__main__":
    main()
