"""Biblioteca da BDGD (ANEEL): catálogo, download e agregação do consumo residencial por município.

Só a tabela de baixa tensão (UCBT_tab) é lida, só as unidades residenciais são somadas e todos os
municípios são mantidos.
"""

import hashlib
import json
import re
import shutil
import time
import zipfile

import pandas as pd
import pyogrio
from pyogrio.raw import read as ler_tabela

from config import (
    ARQ_IBGE,
    CAPITAIS_POR_IBGE,
    ERROS_DE_API,
    FOLGA_DISCO_GB,
    PAUSA_ENTRE_CONSULTAS,
    URL_IBGE,
    br,
    configurar_saida,
    formatar_bytes,
    get_json,
    ler_csv,
    salvar_csv,
)

ANEEL_ORG_ID = "J5unWNi0P2dwjI3y"  # organização da ANEEL no ArcGIS
PORTAL_HOST = "dadosabertos-aneel.opendata.arcgis.com"
ARCGIS = "https://www.arcgis.com/sharing/rest"

# Nome dos arquivos da BDGD, ex.: Enel_SP_390_2025-12-31_V10_20260130-1530
RX_TITULO = re.compile(
    r"^(?P<sigla>.+?)_(?P<cod>\d+)_(?P<data>\d{4}-\d{2}-\d{2})_(?P<versao>[A-Za-z]+\d+)_(?P<envio>\d{8}-\d{4})$"
)

CAMADA = (
    "UCBT_tab"  # unidades consumidoras de baixa tensão (mesmo nome em M10, V10 e V11)
)
ENERGIA = [f"ENE_{mes:02d}" for mes in range(1, 13)]
OBRIGATORIAS = ["MUN", "CLAS_SUB", *ENERGIA]
# Colunas dos indicadores; se faltarem no arquivo, o indicador fica vazio (NaN) e o log avisa.
# A geração distribuída se chama CEG no modelo M10 (até 2020) e CEG_GD a partir de 2021.
OPCIONAIS = ["SIT_ATIV", "DAT_CON", "CEG_GD", "CEG"]
LINHAS_POR_BLOCO = 500_000
# Falhas esperadas ao ler um arquivo da BDGD: disco (OSError), GDAL/pyogrio e processo filho que
# morreu (RuntimeError), memória, zip corrompido e tabela fora do formato esperado (os demais)
ERROS_DE_EXTRACAO = (
    OSError,
    RuntimeError,
    MemoryError,
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
    IndexError,
    zipfile.BadZipFile,
)


class FonteSemDados(ValueError):
    """Arquivo íntegro, mas sem UCs residenciais utilizáveis (defeito do próprio arquivo publicado).

    Exemplos: a UCBT_tab vazia (Coopera 2025), a subclasse sem nenhum valor residencial (Coprel
    2017 e 2018) e um arquivo truncado, sem município nem subclasse (RGE 2018). Baixar e ler de novo
    não muda o resultado; por isso a coleta registra o arquivo e não tenta outra vez.
    """


# Início da situação gravada no registro e no manifesto para esses arquivos
SEM_DADOS = "sem dados na fonte"

MESES = [f"kwh_{mes:02d}" for mes in range(1, 13)]
CHAVE = ["cod_ibge", "mun_valido", "mun_bruto", "clas_sub"]
METRICAS = [
    "n_ucs",
    "n_ativas",
    "n_com_consumo",
    "n_com_gd",
    "n_ligadas_no_ano",
    *MESES,
    "kwh_ano_com_gd",
    "n_uc_mes_negativo",
]
IDENTIFICACAO = ["ano", "cod_distribuidora", "distribuidora", "arquivo_bdgd"]
COLUNAS_SAIDA = IDENTIFICACAO + CHAVE + METRICAS


# =============================================================================
# Catálogo
# =============================================================================
def info_titulo(titulo):
    """Dados extraídos do nome de um arquivo da BDGD, ou None se o nome não segue o padrão."""
    partes = RX_TITULO.match(titulo)
    if partes is None:
        return None
    data = partes["data"]
    return {
        "titulo": titulo,
        "sigla": partes["sigla"],
        "distribuidora": re.sub(r"[_-]+", " ", partes["sigla"]).strip(),
        "cod_distribuidora": int(partes["cod"]),
        "data_referencia": data,
        "ano": int(data[:4]),
        "anual": data.endswith("-12-31"),
        "versao": partes["versao"],
        "envio": partes["envio"],
    }


def _buscar_itens(sessao, org_id):
    """Todos os File Geodatabases publicados pela organização (a busca vem em páginas de 100)."""
    itens = []
    inicio = 1
    while inicio > 0:  # "nextStart" vale -1 na última página
        resposta = get_json(
            sessao,
            f"{ARCGIS}/search",
            params={
                "q": f'orgid:{org_id} AND type:"File Geodatabase"',
                "f": "json",
                "num": 100,
                "start": inicio,
            },
        )
        itens += resposta.get("results", [])
        inicio = resposta.get("nextStart", -1)
        time.sleep(PAUSA_ENTRE_CONSULTAS)
    return itens


def _descobrir_org_id(sessao):
    try:
        return get_json(sessao, f"https://hub.arcgis.com/api/v3/domains/{PORTAL_HOST}")[
            "orgId"
        ]
    except ERROS_DE_API:
        return ANEEL_ORG_ID


def baixar_catalogo(sessao):
    """Tabela com todos os arquivos da BDGD publicados no portal da ANEEL."""
    print("Consultando o catálogo da BDGD no portal da ANEEL...")
    itens = _buscar_itens(sessao, ANEEL_ORG_ID)
    if not itens:  # o código fixo da organização pode ter mudado: pergunta ao portal
        org_id = _descobrir_org_id(sessao)
        if org_id != ANEEL_ORG_ID:
            itens = _buscar_itens(sessao, org_id)

    linhas = []
    for item in itens:
        info = info_titulo(item.get("title", ""))
        if info is None:
            continue
        info["item_id"] = item["id"]
        info["link"] = f"https://{PORTAL_HOST}/datasets/{item['id']}"
        linhas.append(info)
    if not linhas:
        raise RuntimeError(
            f"nenhum arquivo da BDGD encontrado; verifique a internet ou o portal https://{PORTAL_HOST}"
        )

    catalogo = (
        pd.DataFrame(linhas)
        .sort_values(["sigla", "data_referencia", "envio", "item_id"])
        .reset_index(drop=True)
    )
    print(
        f"   {len(catalogo)} arquivos BDGD encontrados "
        f"({catalogo['cod_distribuidora'].nunique()} distribuidoras)."
    )
    return catalogo


def escolher_arquivos(catalogo, anos, distribuidoras=None):
    """Um arquivo por distribuidora e ano: o anual (referência 31/12) com o envio mais recente.
    Ordem da coleta: anos mais recentes primeiro."""
    anuais = catalogo[catalogo["anual"] & catalogo["ano"].isin(anos)]
    if distribuidoras:
        anuais = anuais[anuais["cod_distribuidora"].isin(distribuidoras)]
    return (
        anuais.sort_values("envio")
        .drop_duplicates(["cod_distribuidora", "ano"], keep="last")
        .sort_values(["ano", "titulo"], ascending=[False, True])
        .reset_index(drop=True)
    )


def tamanho_item(sessao, item_id):
    """Tamanho do arquivo em bytes (a busca do catálogo não informa), ou None se desconhecido."""
    time.sleep(PAUSA_ENTRE_CONSULTAS)
    try:
        tamanho = get_json(
            sessao, f"{ARCGIS}/content/items/{item_id}", params={"f": "json"}
        ).get("size")
    except ERROS_DE_API:
        return None
    return int(tamanho) if tamanho and tamanho > 0 else None


def baixar_municipios_ibge(sessao):
    """Lista de municípios do IBGE (código de 7 dígitos, nome, UF e região)."""
    print("Consultando a lista de municípios do IBGE...")
    registros = get_json(sessao, URL_IBGE)
    return (
        pd.DataFrame(registros)
        .rename(
            columns={
                "municipio-id": "cod_ibge",
                "municipio-nome": "nome",
                "UF-id": "cod_uf",
                "UF-sigla": "uf",
                "UF-nome": "nome_uf",
                "regiao-nome": "regiao",
            }
        )[["cod_ibge", "nome", "cod_uf", "uf", "nome_uf", "regiao"]]
        .astype({"cod_ibge": str, "cod_uf": str})
        .sort_values("cod_ibge")
        .reset_index(drop=True)
    )


# =============================================================================
# Download (com retomada) e hash
# =============================================================================
def verificar_espaco(pasta, necessario):
    livre = shutil.disk_usage(pasta).free
    if livre < necessario + FOLGA_DISCO_GB * 1024**3:
        raise RuntimeError(
            f"espaço insuficiente em {pasta}: precisa de {formatar_bytes(necessario)} "
            f"+ {FOLGA_DISCO_GB} GB de folga, livre {formatar_bytes(livre)}"
        )


def _transferir(sessao, url, parcial, ja, tamanho):
    """Grava a resposta em `parcial`, pedindo ao servidor só os bytes a partir de `ja`."""
    cabecalho = {"Range": f"bytes={ja}-"} if ja else {}
    with sessao.get(url, headers=cabecalho, stream=True, timeout=(30, 300)) as resposta:
        resposta.raise_for_status()
        if (
            ja and resposta.status_code != 206
        ):  # o servidor ignorou o Range: recomeça do zero
            ja = 0
        total = tamanho or ja + int(resposta.headers.get("Content-Length") or 0)
        baixado, inicio, ultimo_aviso = ja, time.time(), 0.0
        with open(parcial, "ab" if ja else "wb") as arquivo:
            for bloco in resposta.iter_content(chunk_size=1024 * 1024):
                arquivo.write(bloco)
                baixado += len(bloco)
                agora = time.time()
                if agora - ultimo_aviso > 2:
                    velocidade = (baixado - ja) / max(agora - inicio, 1e-6)
                    porcentagem = f"{100 * baixado / total:5.1f}%" if total else ""
                    print(
                        f"\r   baixando {porcentagem}  {formatar_bytes(baixado)} de "
                        f"{formatar_bytes(total)}  ({formatar_bytes(velocidade)}/s)   ",
                        end="",
                        flush=True,
                    )
                    ultimo_aviso = agora
    print()


def baixar_arquivo(sessao, item_id, destino, tamanho):
    """Baixa um item do portal para `destino`. Durante o download o arquivo se chama `<nome>.part`;
    se a conexão cair, a próxima tentativa (ou execução) continua de onde parou."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(destino.name + ".part")
    url = f"{ARCGIS}/content/items/{item_id}/data"

    if tamanho and parcial.exists() and parcial.stat().st_size > tamanho:
        parcial.unlink()  # .part maior que o arquivo: corrompido, recomeça
    if tamanho:
        verificar_espaco(
            destino.parent,
            tamanho - (parcial.stat().st_size if parcial.exists() else 0),
        )

    for tentativa in range(1, 7):
        ja = parcial.stat().st_size if parcial.exists() else 0
        try:
            if not (tamanho and ja >= tamanho):
                _transferir(sessao, url, parcial, ja, tamanho)
            if tamanho and parcial.stat().st_size != tamanho:
                raise OSError(
                    f"download incompleto ({parcial.stat().st_size} de {tamanho} bytes)"
                )
            parcial.replace(destino)
            return
        except OSError as erro:  # inclui requests.RequestException
            espera = 15 * tentativa
            print(f"\n   conexão falhou ({erro}); nova tentativa em {espera}s...")
            time.sleep(espera)
    raise RuntimeError("não foi possível baixar o arquivo depois de várias tentativas")


def calcular_sha256(arquivo):
    with open(arquivo, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


# =============================================================================
# Leitura do .gdb e agregação (residencial, todos os municípios)
# =============================================================================
def abrir_gdb(arquivo_zip):
    """Caminho do .gdb para o GDAL e a pasta extraída (None se leu direto do zip via /vsizip/)."""
    with zipfile.ZipFile(arquivo_zip) as z:
        nomes = z.namelist()
        tamanho_extraido = sum(info.file_size for info in z.infolist())
    primeiro = next((nome for nome in nomes if ".gdb/" in nome.lower()), None)
    if primeiro is None:
        raise RuntimeError("o zip não contém uma pasta .gdb")
    interno = primeiro[: primeiro.lower().find(".gdb/") + len(".gdb")]
    caminho = f"/vsizip/{arquivo_zip.resolve().as_posix()}/{interno}"

    try:
        pyogrio.list_layers(caminho)
        return caminho, None
    except RuntimeError:  # erros do GDAL/pyogrio
        print("   leitura direta do zip falhou; extraindo o arquivo...")
        verificar_espaco(arquivo_zip.parent, tamanho_extraido)
        pasta = pasta_extraida(arquivo_zip)
        with zipfile.ZipFile(arquivo_zip) as z:
            z.extractall(pasta)
        return str(pasta / interno), pasta


def pasta_extraida(arquivo_zip):
    """Pasta temporária usada quando o .gdb precisa ser descompactado."""
    return arquivo_zip.parent / (arquivo_zip.name + ".extraido")


def normalizar_mun(mun_bruto: pd.Series, codigos_ibge: set) -> pd.Series:
    """Código IBGE do município (texto de 7 dígitos), ou NA se o código não for reconhecido.

    Aceita o código de 7 dígitos e o de 6 dígitos sem o verificador, às vezes com zero à esquerda
    ("0420540", Celesc 2023): os 6 primeiros dígitos já identificam o município.
    """
    por_prefixo = {codigo[:6]: codigo for codigo in codigos_ibge}
    de_seis = mun_bruto.str.lstrip("0").map(por_prefixo)
    return mun_bruto.where(mun_bruto.isin(codigos_ibge), de_seis)


def texto(coluna: pd.Series) -> pd.Series:
    """Coluna como texto sem espaços nas pontas e sem o '.0' de números lidos como decimal."""
    return coluna.astype("string").str.strip().str.replace(r"\.0$", "", regex=True)


def agregar_bloco(df: pd.DataFrame, ano: int) -> pd.DataFrame:
    """Soma as unidades residenciais de um bloco de linhas por (código bruto do município, subclasse).

    A coluna auxiliar n_dat_con_invalida conta datas de ligação preenchidas que não seguem
    dd/mm/aaaa; ela só serve para o aviso no log e não vai para o arquivo final.
    """
    clas_sub = texto(df["CLAS_SUB"]).str.upper().fillna("")
    residencial = clas_sub.str.startswith("RE")
    df = df[residencial]

    energia = df[ENERGIA].apply(pd.to_numeric, errors="coerce")
    kwh = energia.fillna(
        0
    )  # nulo vira 0 na soma (o nulo mascarado é tratado na preparação)
    kwh_ano = kwh.sum(axis=1)
    out = pd.DataFrame(
        {
            "mun_bruto": texto(df["MUN"]).fillna(""),
            "clas_sub": clas_sub[residencial],
            "n_ucs": 1,
            "n_com_consumo": (kwh_ano > 0).astype(int),
            "n_uc_mes_negativo": (energia < 0).sum(axis=1),
        }
    )
    out[MESES] = kwh.to_numpy()

    if "SIT_ATIV" in df.columns:
        out["n_ativas"] = (
            (texto(df["SIT_ATIV"]).str.upper() == "AT").fillna(False).astype(int)
        )
    else:
        out["n_ativas"] = float("nan")

    gd = next((coluna for coluna in ("CEG_GD", "CEG") if coluna in df.columns), None)
    if gd is not None:
        com_gd = texto(df[gd]).fillna("").ne("")
        out["n_com_gd"] = com_gd.astype(int)
        out["kwh_ano_com_gd"] = kwh_ano.where(com_gd, 0)
    else:
        out["n_com_gd"] = float("nan")
        out["kwh_ano_com_gd"] = float("nan")

    if "DAT_CON" in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df["DAT_CON"]):
            datas, invalidas = df["DAT_CON"], pd.Series(False, index=df.index)
        else:
            bruto = texto(df["DAT_CON"])
            datas = pd.to_datetime(bruto, format="%d/%m/%Y", errors="coerce")
            invalidas = bruto.fillna("").ne("") & datas.isna()
        out["n_ligadas_no_ano"] = (datas.dt.year == ano).fillna(False).astype(int)
        out["n_dat_con_invalida"] = invalidas.astype(int)
    else:
        out["n_ligadas_no_ano"] = float("nan")
        out["n_dat_con_invalida"] = 0

    # min_count=1: indicador sem a coluna no arquivo continua vazio (NaN) em vez de virar 0
    return out.groupby(["mun_bruto", "clas_sub"], as_index=False).sum(min_count=1)


def processar_bdgd(gdb: str, ano: int, codigos_ibge: set) -> pd.DataFrame:
    """Lê a UCBT_tab do .gdb em blocos e devolve o consumo residencial somado por
    (município, subclasse)."""
    camadas = {linha[0].upper(): linha[0] for linha in pyogrio.list_layers(gdb)}
    camada = camadas.get(CAMADA.upper())
    if camada is None:
        raise KeyError(f"a tabela {CAMADA} não existe neste arquivo")

    info = pyogrio.read_info(gdb, layer=camada)
    campos = {campo.upper(): campo for campo in info["fields"]}
    faltando = [coluna for coluna in OBRIGATORIAS if coluna not in campos]
    if faltando:
        raise KeyError(f"{camada} não tem as colunas {faltando}")
    presentes = [coluna for coluna in OPCIONAIS if coluna in campos]
    if "CEG_GD" in presentes and "CEG" in presentes:
        presentes.remove("CEG")
    for coluna in ("SIT_ATIV", "DAT_CON"):
        if coluna not in presentes:
            print(f"   aviso: coluna {coluna} ausente; o indicador fica vazio")
    if "CEG_GD" not in presentes and "CEG" not in presentes:
        print("   aviso: coluna CEG_GD/CEG ausente; os indicadores de GD ficam vazios")
    colunas = [campos[coluna] for coluna in OBRIGATORIAS + presentes]
    total = int(info.get("features") or -1)  # -1 = o arquivo não informa a quantidade

    partes, lidos, subclasses = [], 0, pd.Series(dtype="int64")
    while total < 0 or lidos < total:
        resultado = ler_tabela(
            gdb,
            layer=camada,
            columns=colunas,
            read_geometry=False,
            skip_features=lidos,
            max_features=LINHAS_POR_BLOCO,
        )
        meta, dados = resultado[0], resultado[3]
        n = len(dados[0]) if len(dados) else 0
        if n == 0:
            break
        bloco = pd.DataFrame(dict(zip(meta["fields"], dados, strict=True)))
        bloco.columns = [coluna.upper() for coluna in bloco.columns]
        subclasses = subclasses.add(
            texto(bloco["CLAS_SUB"]).fillna("").value_counts(), fill_value=0
        )
        partes.append(agregar_bloco(bloco, ano))
        lidos += n
        print(f"\r   {camada} {br(lidos):>12} registros lidos", end="", flush=True)
        if n < LINHAS_POR_BLOCO:
            break
    print()

    if not partes:
        raise FonteSemDados(f"a tabela {camada} não tem nenhuma linha")
    agregado = (
        pd.concat(partes)
        .groupby(["mun_bruto", "clas_sub"], as_index=False)
        .sum(min_count=1)
    )
    if agregado.empty:
        encontradas = ", ".join(
            f"{subclasse or 'vazia'}: {br(n)}"
            for subclasse, n in subclasses.sort_values(ascending=False).head(5).items()
        )
        raise FonteSemDados(
            f"nenhuma UC com subclasse residencial (RE*) nas {br(lidos)} linhas da {camada}"
            f" (subclasses: {encontradas})"
        )
    invalidas = int(agregado.pop("n_dat_con_invalida").sum())
    if invalidas:
        print(
            f"   aviso: {br(invalidas)} datas de ligação (DAT_CON) fora do formato dd/mm/aaaa"
        )

    # O código do município é normalizado depois da soma (poucos valores distintos). Os códigos
    # válidos perdem o valor bruto, para que "3550308" e "3550308.0" caiam na mesma linha.
    agregado["cod_ibge"] = normalizar_mun(agregado["mun_bruto"], codigos_ibge)
    agregado["mun_valido"] = agregado["cod_ibge"].notna()
    agregado["mun_bruto"] = agregado["mun_bruto"].where(~agregado["mun_valido"], "")
    agregado["cod_ibge"] = agregado["cod_ibge"].fillna("")
    return agregado.groupby(CHAVE, as_index=False)[METRICAS].sum(min_count=1)


def processar_arquivo_no_filho(item, arquivo_zip, pasta_parciais):
    """Ponto de entrada da extração num processo Python separado (ver 1_coletar_bdgd.extrair_isolado).

    A leitura do .gdb usa bibliotecas nativas (GDAL/pyogrio); numa coleta longa, elas chegaram a
    corromper a memória do processo. Num processo próprio, uma falha atinge só o arquivo da vez.
    """
    configurar_saida()
    return processar_arquivo(item, arquivo_zip, pasta_parciais)


def processar_arquivo(item, arquivo_zip, pasta_parciais):
    """Agrega o consumo residencial de um .gdb.zip e salva em <pasta_parciais>/<titulo>.csv.gz."""
    codigos_ibge = set(ler_csv(ARQ_IBGE, dtype={"cod_ibge": str})["cod_ibge"])
    gdb, pasta = abrir_gdb(arquivo_zip)
    try:
        resultado = processar_bdgd(gdb, item["ano"], codigos_ibge)
    finally:
        if pasta is not None:
            shutil.rmtree(pasta, ignore_errors=True)

    resultado = (
        resultado.assign(
            ano=item["ano"],
            cod_distribuidora=item["cod_distribuidora"],
            distribuidora=item["distribuidora"],
            arquivo_bdgd=item["titulo"],
        )
        .round({coluna: 3 for coluna in MESES + ["kwh_ano_com_gd"]})[COLUNAS_SAIDA]
        .sort_values(CHAVE)
        .reset_index(drop=True)
    )

    destino = pasta_parciais / f"{item['titulo']}.csv.gz"
    salvar_csv(resultado, destino)
    mostrar_resumo(resultado)
    return destino


def mostrar_resumo(resultado):
    """Consumo residencial do arquivo, das capitais presentes e do que ficou sem município válido."""
    kwh_ano = resultado[MESES].sum(axis=1)
    invalido = kwh_ano[~resultado["mun_valido"]].sum()
    print(
        f"   OK: {br(resultado['n_ucs'].sum())} UCs residenciais, {br(kwh_ano.sum() / 1e6, 1)} GWh"
        f" em {resultado['cod_ibge'].nunique()} municípios"
        + (f" ({br(invalido / 1e6, 1)} GWh com MUN inválido)" if invalido else "")
    )
    por_capital = kwh_ano.groupby(resultado["cod_ibge"]).sum()
    for cod_ibge, kwh in por_capital.items():
        if cod_ibge in CAPITAIS_POR_IBGE and kwh > 1e6:
            print(f"   {CAPITAIS_POR_IBGE[cod_ibge].nome}: {br(kwh / 1e6, 1)} GWh")


# =============================================================================
# Registro por arquivo, unificação e manifesto
# =============================================================================
def caminho_parcial(pasta_parciais, titulo):
    return pasta_parciais / f"{titulo}.csv.gz"


def caminho_registro(pasta_parciais, titulo):
    """Tamanho, sha256 e situação de cada arquivo baixado, gravados ao lado do parcial."""
    return pasta_parciais / f"{titulo}.json"


def gravar_registro(pasta_parciais, titulo, tamanho, sha256, status):
    registro = {"tamanho_bytes": tamanho, "sha256": sha256, "status": status}
    caminho_registro(pasta_parciais, titulo).write_text(
        json.dumps(registro), encoding="utf-8"
    )


def ler_registro(pasta_parciais, titulo):
    caminho = caminho_registro(pasta_parciais, titulo)
    if caminho.exists():
        return json.loads(caminho.read_text(encoding="utf-8"))
    if caminho_parcial(pasta_parciais, titulo).exists():
        return {"tamanho_bytes": None, "sha256": None, "status": "ok"}
    return {"tamanho_bytes": None, "sha256": None, "status": "pendente"}


def montar_unificado(plano, pasta_parciais):
    """Junta os parciais dos arquivos do plano (um por distribuidora e ano) numa tabela só."""
    tabelas = [
        ler_csv(
            caminho_parcial(pasta_parciais, titulo),
            dtype={"cod_ibge": str, "mun_bruto": str, "clas_sub": str},
            keep_default_na=False,
            na_values={coluna: [""] for coluna in METRICAS},
        )
        for titulo in plano["titulo"]
        if caminho_parcial(pasta_parciais, titulo).exists()
    ]
    if not tabelas:
        raise RuntimeError(f"nenhum arquivo processado em {pasta_parciais}")
    return (
        pd.concat(tabelas, ignore_index=True)
        .sort_values(["ano", "cod_distribuidora", *CHAVE])
        .reset_index(drop=True)
    )


def montar_manifesto(plano, pasta_parciais):
    """Arquivos da BDGD do plano, com id, link, tamanho, sha256 do zip e situação (ok, erro ou pendente)."""
    registros = pd.DataFrame(
        [ler_registro(pasta_parciais, titulo) for titulo in plano["titulo"]],
        columns=["tamanho_bytes", "sha256", "status"],
    )
    colunas = [
        "ano",
        "cod_distribuidora",
        "distribuidora",
        "titulo",
        "versao",
        "envio",
        "item_id",
        "link",
    ]
    return (
        pd.concat([plano[colunas].reset_index(drop=True), registros], axis=1)
        .astype({"tamanho_bytes": "Int64"})
        .sort_values(["ano", "cod_distribuidora"])
        .reset_index(drop=True)
    )
