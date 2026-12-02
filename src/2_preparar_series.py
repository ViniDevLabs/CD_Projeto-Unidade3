"""Passo 2: séries mensais do consumo residencial das 27 capitais e das 27 UFs.

Lê o agregado da coleta (data/interim/bdgd_residencial_municipio.csv.gz), soma o consumo por capital
e por UF, aplica as regras de qualidade e acrescenta a cada mês o que já era conhecido em dezembro do
ano anterior: o consumo do mesmo mês no último ano válido e os indicadores do último ano válido. Não
há imputação: o que é inválido fica vazio.

Regras de qualidade (motivo de um mês inválido), da mais para a menos prioritária:
    sem_arquivo     a distribuidora principal da unidade não tem arquivo no ano; na UF, também quando
                    falta uma distribuidora com 1% ou mais das UCs do ano anterior e as UCs caem mais
                    de 5%
    erro_na_fonte   a unidade não aparece no arquivo, ou as UCs ou o kWh do ano ficam fora de 50%–200%
                    da mediana da unidade nos anos de treino (o ano de teste não entra na mediana),
                    ou o arquivo da distribuidora principal tem um erro identificado na inspeção
                    (lista ERROS_IDENTIFICADOS, com a evidência de cada caso)
    ano_repetido    os 12 meses diferem menos de 1%, somados, dos do ano anterior: o arquivo repete a
                    energia do ano anterior
    mes_zerado      kWh do mês <= 0 (na coleta, energia ausente vira 0: nulo mascarado)
    queda_drastica  kWh do mês abaixo de 50% da mediana dos meses válidos do mesmo ano

Indicadores fora da faixa plausível (LIMITES_INDICADORES) ficam vazios naquele ano, sem invalidar o
kWh: são campos mal preenchidos na fonte (por exemplo, a GD marcada em todas as UCs).

Saídas: data/processed/serie_capitais.csv, serie_ufs.csv e composicao_uf_ano.csv, além de
reports/qualidade_preparacao.csv. Colunas e regras: data/processed/dicionario_dados.md.
"""

import pandas as pd

import config
from bdgd import MESES, METRICAS, SEM_DADOS
from config import CAPITAIS, br

# UCs e kWh do ano em relação à mediana da unidade nos anos de treino
FAIXA_ANO_VALIDO = (0.5, 2.0)
# Diferença máxima (soma dos 12 meses, em fração do ano) para o ano ser cópia do anterior
REPETICAO_ANO = 0.01
# Mês abaixo desta fração da mediana dos meses válidos do ano: queda drástica
QUEDA_MES = 0.5
# Queda das UCs da UF que, com uma distribuidora ausente, invalida o ano
QUEDA_UCS_UF = 0.05
# Fração das UCs da UF a partir da qual a ausência da distribuidora conta
FRACAO_DISTRIBUIDORA = 0.01
# Meses acima desta fração da mediana do ano são mantidos e só contados no relatório
PICO_MES = 1.5
# Faixa plausível de cada indicador, em % das UCs: (mínimo, máximo), com o mínimo exclusivo.
# Fora dela, o campo da fonte está vazio ou mal preenchido, e o indicador do ano fica vazio:
#   ucs_ativas      menos de 50% das UCs ativas: SIT_ATIV mal preenchido
#   pct_baixa_renda até 0,1% das UCs (algumas dezenas numa capital): a subclasse não separa a
#                   baixa renda
#   pct_gd          nenhuma UC com GD (CEG vazio) ou mais de 50% (CEG preenchido em todas)
#   taxa_ligacoes   nenhuma ligação (DAT_CON vazio) ou mais de 50% das UCs (DAT_CON regravado
#                   num recadastramento)
LIMITES_INDICADORES = {
    "ucs_ativas": (50, 100),
    "pct_baixa_renda": (0.1, 100),
    "pct_gd": (0, 50),
    "taxa_ligacoes": (0, 50),
}
# As demais subclasses residenciais (RE2–RE6, REBP...) são de baixa renda
SUBCLASSES_COMUNS = ["RE1", "RE"]
# Erros da fonte que as regras automáticas não separam dos anos normais, achados na inspeção:
# (código da distribuidora, ano) -> evidência. Invalidam o ano da unidade atendida por ela.
ERROS_IDENTIFICADOS = {
    (7019, 2019): (
        "Amazonas Energia 2019: 16% das UCs residenciais de Manaus, todas marcadas como ativas,"
        " sem consumo no ano (0,2% a 2,4% de 2020 a 2025); kWh 35% abaixo da mediana com as"
        " UCs a 94% dela; salto de 53% para 2020 com 10% a mais de UCs"
    ),
}
MOTIVOS_DO_ANO = ["sem_arquivo", "erro_na_fonte", "ano_repetido"]
MOTIVOS = [*MOTIVOS_DO_ANO, "mes_zerado", "queda_drastica"]
INDICADORES = ["ucs_ativas", "pct_baixa_renda", "pct_gd", "taxa_ligacoes"]
REFERENCIAS = [f"{indicador}_ref" for indicador in INDICADORES]


# =============================================================================
# Leitura, UF de cada linha e composição das UFs
# =============================================================================
def carregar():
    residencial = config.ler_csv(
        config.ARQ_RESIDENCIAL,
        dtype={"cod_ibge": str, "mun_bruto": str, "clas_sub": str},
        keep_default_na=False,
        na_values={coluna: [""] for coluna in METRICAS},
    )
    municipios = config.ler_csv(config.ARQ_IBGE, dtype={"cod_ibge": str, "cod_uf": str})
    return residencial, municipios


def uf_predominante(validas, chave, nome):
    """UF com mais kWh em cada grupo de `chave` (empate resolvido pela sigla)."""
    return (
        validas.groupby([*chave, "uf"], as_index=False)["kwh_ano"]
        .sum()
        .sort_values([*chave, "kwh_ano", "uf"])
        .drop_duplicates(chave, keep="last")
        .rename(columns={"uf": nome})
        .drop(columns="kwh_ano")
    )


def atribuir_uf(residencial, municipios):
    """UF de cada linha: a do município ou, com MUN inválido, a UF predominante da distribuidora no
    mesmo arquivo (se o arquivo não tem nenhum município válido, a dos outros anos)."""
    com_uf = residencial.assign(
        uf=residencial["cod_ibge"].map(municipios.set_index("cod_ibge")["uf"]),
        kwh_ano=residencial[MESES].sum(axis=1),
    )
    validas = com_uf[com_uf["mun_valido"]]
    return (
        com_uf.merge(
            uf_predominante(validas, ["cod_distribuidora", "ano"], "uf_no_arquivo"),
            on=["cod_distribuidora", "ano"],
            how="left",
        )
        .merge(
            uf_predominante(validas, ["cod_distribuidora"], "uf_da_distribuidora"),
            on="cod_distribuidora",
            how="left",
        )
        .assign(
            atribuido=lambda d: d["uf"].isna(),
            uf=lambda d: (
                d["uf"].fillna(d["uf_no_arquivo"]).fillna(d["uf_da_distribuidora"])
            ),
        )
        .drop(columns=["uf_no_arquivo", "uf_da_distribuidora"])
    )


def montar_composicao(com_uf):
    """UCs e kWh de cada distribuidora em cada UF e ano (transparência da série das UFs)."""
    return (
        com_uf.assign(kwh_mun_invalido=lambda d: d["kwh_ano"].where(d["atribuido"], 0))
        .groupby(["uf", "ano", "cod_distribuidora", "distribuidora"], as_index=False)
        .agg(
            ucs=("n_ucs", "sum"),
            kwh=("kwh_ano", "sum"),
            kwh_mun_invalido=("kwh_mun_invalido", "sum"),
        )
        .round({"kwh": 3, "kwh_mun_invalido": 3})
        .sort_values(["uf", "ano", "cod_distribuidora"])
        .reset_index(drop=True)
    )


def distribuidoras_ausentes(composicao):
    """Distribuidoras com 1% ou mais das UCs de uma UF que não aparecem nela no ano seguinte (com a UF
    presente nos dois anos). A coluna `caiu` indica se as UCs da UF caíram mais de 5% nesse ano."""
    ucs_uf = composicao.groupby(["uf", "ano"], as_index=False)["ucs"].sum()
    variacao = ucs_uf.merge(
        ucs_uf.assign(ano=ucs_uf["ano"] + 1),
        on=["uf", "ano"],
        suffixes=("", "_anterior"),
    ).assign(caiu=lambda d: d["ucs"] < (1 - QUEDA_UCS_UF) * d["ucs_anterior"])
    return (
        composicao.assign(
            fracao=lambda d: (
                d["ucs"] / d.groupby(["uf", "ano"])["ucs"].transform("sum")
            ),
            ano=lambda d: d["ano"] + 1,
        )
        .loc[
            lambda d: (
                (d["fracao"] >= FRACAO_DISTRIBUIDORA) & (d["ano"] <= config.ANO_TESTE)
            )
        ]
        .merge(
            composicao[["uf", "ano", "cod_distribuidora"]],
            on=["uf", "ano", "cod_distribuidora"],
            how="left",
            indicator=True,
        )
        .loc[lambda d: d["_merge"] == "left_only"]
        .merge(variacao[["uf", "ano", "caiu"]], on=["uf", "ano"])
        .loc[:, ["uf", "ano", "cod_distribuidora", "distribuidora", "fracao", "caiu"]]
        .reset_index(drop=True)
    )


# =============================================================================
# Série de um nível (capitais ou UFs)
# =============================================================================
def soma_estrita(valores):
    """Soma que fica vazia se faltar algum valor (coluna ausente no arquivo de uma distribuidora)."""
    return valores.sum(skipna=False)


def somar_por_ano(linhas, unidade, unidades):
    """kWh de cada mês (em colunas) e indicadores por unidade e ano, com todas as unidades e anos."""
    grade = pd.MultiIndex.from_product(
        [unidades, config.ANOS_BDGD], names=[unidade, "ano"]
    )
    return (
        linhas.assign(
            n_baixa_renda=lambda d: d["n_ucs"].where(
                ~d["clas_sub"].isin(SUBCLASSES_COMUNS), 0
            ),
            kwh_atribuido=lambda d: d["kwh_ano"].where(d["atribuido"], 0),
        )
        .groupby([unidade, "ano"])
        .agg(
            ucs=("n_ucs", "sum"),
            ucs_ativas=("n_ativas", soma_estrita),
            n_baixa_renda=("n_baixa_renda", "sum"),
            n_com_gd=("n_com_gd", soma_estrita),
            n_ligadas=("n_ligadas_no_ano", soma_estrita),
            n_distribuidoras=("cod_distribuidora", "nunique"),
            kwh_ano=("kwh_ano", "sum"),
            kwh_atribuido=("kwh_atribuido", "sum"),
            **{mes: (mes, "sum") for mes in MESES},
        )
        .reindex(grade)
        .assign(
            pct_baixa_renda=lambda d: 100 * d["n_baixa_renda"] / d["ucs"],
            pct_gd=lambda d: 100 * d["n_com_gd"] / d["ucs"],
            taxa_ligacoes=lambda d: 100 * d["n_ligadas"] / d["ucs"],
            pct_kwh_atribuido=lambda d: 100 * d["kwh_atribuido"] / d["kwh_ano"],
        )
        .reset_index()
    )


def motivo_do_ano(anual, unidade, principal, arquivos, faltando):
    """Motivo de invalidade de cada unidade-ano ('' = ano válido): sem_arquivo, erro_na_fonte ou
    ano_repetido (tabela `anual` ordenada por unidade e ano)."""
    pares = list(zip(anual[unidade], anual["ano"], strict=True))
    sem_arquivo = pd.Series(
        [
            (principal[chave], ano) not in arquivos or (chave, ano) in faltando
            for chave, ano in pares
        ],
        index=anual.index,
    )
    identificado = pd.Series(
        [(principal[chave], ano) in ERROS_IDENTIFICADOS for chave, ano in pares],
        index=anual.index,
    )
    # min_count=12: sem o ano anterior completo, a diferença fica vazia e o ano não é repetido
    anterior = anual.groupby(unidade)[MESES].shift()
    diferenca = (anual[MESES] - anterior).abs().sum(axis=1, min_count=12) / anual[
        MESES
    ].sum(axis=1, min_count=12)
    repetido = diferenca < REPETICAO_ANO
    sem_dado = anual["kwh_ano"].isna() | (anual["kwh_ano"] <= 0)
    base = anual[
        (anual["ano"] < config.ANO_TESTE)
        & ~sem_arquivo
        & ~sem_dado
        & ~identificado
        & ~repetido
    ]
    mediana = base.groupby(unidade)[["ucs", "kwh_ano"]].median()
    razao = anual[["ucs", "kwh_ano"]] / mediana.reindex(anual[unidade]).to_numpy()
    minimo, maximo = FAIXA_ANO_VALIDO
    fora = ((razao < minimo) | (razao > maximo)).any(axis=1)
    return (
        pd.Series("", index=anual.index)
        .mask(repetido, "ano_repetido")
        .mask(sem_dado | fora | identificado, "erro_na_fonte")
        .mask(sem_arquivo, "sem_arquivo")
    )


def indicadores_plausiveis(anual):
    """Esvazia os indicadores fora da faixa plausível e anota quais foram descartados em cada ano."""
    em_pct = anual.assign(ucs_ativas=100 * anual["ucs_ativas"] / anual["ucs"])
    fora = pd.DataFrame(
        {
            indicador: (em_pct[indicador] <= minimo) | (em_pct[indicador] > maximo)
            for indicador, (minimo, maximo) in LIMITES_INDICADORES.items()
        }
    )
    return anual.assign(
        **{
            indicador: anual[indicador].mask(fora[indicador])
            for indicador in INDICADORES
        },
        indicadores_descartados=fora.apply(
            lambda linha: ",".join(linha.index[linha]), axis=1
        ),
    )


def anterior_valido(tabela, grupos, coluna):
    """Último valor não vazio de `coluna` antes de cada linha, no mesmo grupo (tabela já ordenada)."""
    return tabela.groupby(grupos)[coluna].transform(
        lambda valores: valores.ffill().shift()
    )


def serie_mensal(anual, unidade):
    """Uma linha por unidade e mês, com as regras mensais, o consumo do mesmo mês no último ano
    válido (kwh_ref) e os indicadores do último ano válido (*_ref)."""
    ano_valido = anual["motivo"] == ""
    indicadores = anual.assign(
        **{coluna: anual[coluna].where(ano_valido) for coluna in ["ucs", *INDICADORES]}
    ).sort_values([unidade, "ano"])
    indicadores = indicadores.assign(
        **{
            referencia: anterior_valido(indicadores, unidade, indicador)
            for indicador, referencia in zip(INDICADORES, REFERENCIAS, strict=True)
        }
    )

    mensal = (
        indicadores.melt(
            id_vars=[coluna for coluna in indicadores.columns if coluna not in MESES],
            value_vars=MESES,
            var_name="mes",
            value_name="kwh_bruto",
        )
        .assign(mes=lambda d: d["mes"].str[-2:].astype(int))
        .sort_values([unidade, "mes", "ano"])
    )
    zerado = (mensal["motivo"] == "") & (mensal["kwh_bruto"] <= 0)
    mensal["motivo"] = mensal["motivo"].mask(zerado, "mes_zerado")
    validos = mensal["kwh_bruto"].where(mensal["motivo"] == "")
    mediana_do_ano = validos.groupby([mensal[unidade], mensal["ano"]]).transform(
        "median"
    )
    mensal["motivo"] = mensal["motivo"].mask(
        validos < QUEDA_MES * mediana_do_ano, "queda_drastica"
    )

    mensal = mensal.assign(
        pico=validos > PICO_MES * mediana_do_ano,
        valido=mensal["motivo"] == "",
        kwh=lambda d: d["kwh_bruto"].where(d["valido"]),
        ano_com_kwh=lambda d: d["ano"].where(d["valido"]),
    )
    return mensal.assign(
        kwh_ref=anterior_valido(mensal, [unidade, "mes"], "kwh"),
        anos_desde_ref=lambda d: (
            d["ano"] - anterior_valido(d, [unidade, "mes"], "ano_com_kwh")
        ),
        data=lambda d: d["ano"].astype(str) + "-" + d["mes"].astype(str).str.zfill(2),
        conjunto=lambda d: d["ano"].map(
            lambda ano: "teste" if ano >= config.ANO_TESTE else "treino"
        ),
    ).sort_values([unidade, "ano", "mes"])


def montar_serie(
    linhas, unidade, *, principal, arquivos, faltando, identificacao, extras=()
):
    """Série mensal de um nível, com as colunas na ordem do dicionário de dados (e `pico` e
    `indicadores_descartados`, que só servem ao relatório de qualidade)."""
    anual = somar_por_ano(linhas, unidade, list(principal))
    anual["motivo"] = motivo_do_ano(anual, unidade, principal, arquivos, faltando)
    anual = indicadores_plausiveis(anual)
    colunas = [
        *identificacao.columns,
        *["data", "ano", "mes", "kwh", "kwh_bruto", "ucs", *INDICADORES, *extras],
        *[
            "kwh_ref",
            "anos_desde_ref",
            *REFERENCIAS,
            "valido",
            "motivo",
            "conjunto",
            "pico",
            "indicadores_descartados",
        ],
    ]
    return (
        identificacao.merge(serie_mensal(anual, unidade), on=unidade, how="left")
        .loc[:, colunas]
        .astype(
            {
                "ucs": "Int64",
                "ucs_ativas": "Int64",
                "ucs_ativas_ref": "Int64",
                "anos_desde_ref": "Int64",
            }
        )
        .round({"kwh": 3, "kwh_bruto": 3, "kwh_ref": 3})
        .round(
            {coluna: 4 for coluna in colunas if coluna.startswith(("pct_", "taxa_"))}
        )
        .reset_index(drop=True)
    )


# =============================================================================
# Relatório de qualidade
# =============================================================================
def linha(nivel, regra, acao, meses, casos):
    return {
        "nivel": nivel,
        "regra": regra,
        "acao": acao,
        "meses": meses,
        "casos": "; ".join(casos),
    }


def resumo_da_serie(nivel, serie, rotulo):
    """Quantos meses cada regra invalidou, em quais unidades e anos (ou meses), e os picos mantidos."""
    serie = serie.assign(rotulo=rotulo)
    linhas = []
    for motivo in MOTIVOS:
        casos = serie[serie["motivo"] == motivo]
        quando = casos["ano"].astype(str) if motivo in MOTIVOS_DO_ANO else casos["data"]
        nomes = dict.fromkeys(
            casos["rotulo"] + " " + quando
        )  # sem repetir, na ordem da série
        linhas.append(linha(nivel, motivo, "mês inválido", len(casos), nomes))
    # uma linha por unidade e ano, só nos anos válidos (nos inválidos, os indicadores já são vazios)
    descartes = serie[(serie["mes"] == 1) & ~serie["motivo"].isin(MOTIVOS_DO_ANO)]
    for indicador, (minimo, maximo) in LIMITES_INDICADORES.items():
        casos = descartes[descartes["indicadores_descartados"].str.contains(indicador)]
        regra = f"{indicador} fora da faixa plausível ({minimo:g}% a {maximo:g}%)"
        nomes = casos["rotulo"] + " " + casos["ano"].astype(str)
        linhas.append(linha(nivel, regra, "indicador vazio", 12 * len(casos), nomes))
    picos = serie[serie["pico"]]
    regra = f"pico acima de {PICO_MES:.0%} da mediana do ano"
    linhas.append(
        linha(
            nivel, regra, "mantido", len(picos), picos["rotulo"] + " " + picos["data"]
        )
    )
    return linhas


def resumo_da_fonte(ausentes, composicao, residencial, manifesto):
    """Situações da fonte que não invalidam meses, mas precisam ficar registradas."""
    sem_dados = manifesto[manifesto["status"].str.startswith(SEM_DADOS)]
    mantidas = ausentes[~ausentes["caiu"]].astype({"ano": str})
    atribuido = composicao[composicao["kwh_mun_invalido"] > 0].assign(
        ano=lambda d: d["ano"].astype(str),
        gwh=lambda d: (d["kwh_mun_invalido"] / 1e6).round(3).astype(str),
    )
    negativos = residencial.groupby("arquivo_bdgd")["n_uc_mes_negativo"].sum()
    negativos = negativos[negativos > 0]
    return [
        linha(
            "coleta",
            "erro da fonte identificado na inspeção (ERROS_IDENTIFICADOS)",
            "erro_na_fonte",
            0,  # os meses afetados aparecem na regra erro_na_fonte
            list(ERROS_IDENTIFICADOS.values()),
        ),
        linha(
            "coleta",
            "arquivo da BDGD sem UCs residenciais utilizáveis (defeito do arquivo publicado)",
            "fora das séries",
            0,  # os meses afetados aparecem na regra sem_arquivo
            sem_dados["titulo"].tolist(),
        ),
        linha(
            "ufs",
            "distribuidora com 1% ou mais das UCs ausente, sem queda de UCs da UF",
            "mantido",
            0,
            [f"{d.uf} {d.ano} ({d.distribuidora})" for d in mantidas.itertuples()],
        ),
        linha(
            "ufs",
            "kWh com MUN inválido, atribuído à UF predominante da distribuidora",
            "mantido",
            0,
            [
                f"{d.uf} {d.ano} ({d.distribuidora}: {d.gwh} GWh)"
                for d in atribuido.itertuples()
            ],
        ),
        linha(
            "coleta",
            "UC-meses com kWh negativo, somados como estão",
            "mantido",
            int(negativos.sum()),
            [f"{arquivo} ({n})" for arquivo, n in negativos.items()],
        ),
    ]


# =============================================================================
# Execução
# =============================================================================
def mostrar_validade(nome, serie):
    """Meses válidos por ano, somando as 27 unidades (27 × 12 = 324 no máximo)."""
    validos = serie.groupby("ano")["valido"].sum()
    motivos = serie.loc[~serie["valido"], "motivo"].value_counts()
    print(f"\n{nome}: meses válidos por ano (de 324)")
    print("   " + " · ".join(f"{ano}: {n}" for ano, n in validos.items()))
    print(
        "   inválidos: " + ", ".join(f"{motivo} {n}" for motivo, n in motivos.items())
    )


def main():
    config.configurar_saida()
    residencial, municipios = carregar()
    com_uf = atribuir_uf(residencial, municipios)
    if com_uf["uf"].isna().any():
        raise RuntimeError(
            "há linhas sem UF mesmo após a atribuição pela distribuidora"
        )
    arquivos = set(
        zip(residencial["cod_distribuidora"], residencial["ano"], strict=True)
    )
    composicao = montar_composicao(com_uf)
    ausentes = distribuidoras_ausentes(composicao)
    faltando = set(
        ausentes.loc[ausentes["caiu"], ["uf", "ano"]].itertuples(index=False, name=None)
    )

    regioes = municipios.set_index("cod_ibge")["regiao"]
    id_capitais = pd.DataFrame(
        [(c.cod_ibge, c.nome, c.uf, regioes[c.cod_ibge]) for c in CAPITAIS],
        columns=["cod_ibge", "nome", "uf", "regiao"],
    ).sort_values("cod_ibge")
    id_ufs = (
        municipios[["cod_uf", "nome_uf", "uf", "regiao"]]
        .drop_duplicates()
        .rename(columns={"cod_uf": "cod_ibge", "nome_uf": "nome"})
        .sort_values("cod_ibge")
    )
    capitais = montar_serie(
        com_uf[com_uf["cod_ibge"].isin(id_capitais["cod_ibge"])],
        "cod_ibge",
        principal={capital.cod_ibge: capital.cod_distribuidora for capital in CAPITAIS},
        arquivos=arquivos,
        faltando=set(),
        identificacao=id_capitais,
    )
    ufs = montar_serie(
        com_uf,
        "uf",
        principal={capital.uf: capital.cod_distribuidora for capital in CAPITAIS},
        arquivos=arquivos,
        faltando=faltando,
        identificacao=id_ufs,
        extras=("n_distribuidoras", "pct_kwh_atribuido"),
    ).astype({"n_distribuidoras": "Int64"})

    # Conferências: grade completa (27 unidades × 108 meses) e capital nunca maior que a própria UF
    for serie in (capitais, ufs):
        assert len(serie) == 27 * 12 * len(config.ANOS_BDGD), (
            "a grade deveria ter 2.916 linhas"
        )
    pares = capitais.merge(ufs, on=["uf", "ano", "mes"], suffixes=("_capital", "_uf"))
    capital_maior = pares["kwh_bruto_capital"] > pares["kwh_bruto_uf"] + 1e-6
    assert not capital_maior.any(), "kWh da capital maior que o da UF"

    qualidade = pd.DataFrame(
        resumo_da_serie("capitais", capitais, capitais["nome"])
        + resumo_da_serie("ufs", ufs, ufs["uf"])
        + resumo_da_fonte(
            ausentes, composicao, residencial, config.ler_csv(config.ARQ_MANIFESTO_BDGD)
        )
    )
    config.salvar_csv(
        capitais.drop(columns=["pico", "indicadores_descartados"]),
        config.ARQ_SERIE_CAPITAIS,
    )
    config.salvar_csv(
        ufs.drop(columns=["pico", "indicadores_descartados"]), config.ARQ_SERIE_UFS
    )
    config.salvar_csv(composicao, config.ARQ_COMPOSICAO_UF)
    config.salvar_csv(qualidade, config.ARQ_QUALIDADE)

    print(
        f"Agregado da coleta: {br(len(residencial))} linhas de {len(arquivos)} arquivos."
    )
    mostrar_validade("Capitais", capitais)
    mostrar_validade("UFs", ufs)
    print()
    for caminho in (
        config.ARQ_SERIE_CAPITAIS,
        config.ARQ_SERIE_UFS,
        config.ARQ_COMPOSICAO_UF,
        config.ARQ_QUALIDADE,
    ):
        print(f"   gravado: {caminho.relative_to(config.RAIZ)}")


if __name__ == "__main__":
    main()
