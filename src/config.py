"""Configurações e utilitários compartilhados pelos scripts do projeto.

Todos os caminhos são relativos à raiz do repositório, para que o pipeline rode igual em qualquer
computador.
"""

import io
import sys
import time
from pathlib import Path
from typing import NamedTuple

import pandas as pd
import requests

# =============================================================================
# Pastas e arquivos
# =============================================================================
RAIZ = Path(__file__).resolve().parent.parent
PASTA_DADOS = RAIZ / "data"
PASTA_RAW = PASTA_DADOS / "raw"
PASTA_BDGD_RAW = (
    PASTA_RAW / "bdgd"
)  # zips temporários, .part e log da coleta (fora do git)
PASTA_INTERIM = PASTA_DADOS / "interim"
PASTA_BDGD_PARCIAIS = (
    PASTA_INTERIM / "bdgd_parciais"
)  # um agregado por arquivo (fora do git)

ARQ_CATALOGO_BDGD = PASTA_RAW / "catalogo_bdgd_aneel.csv"
ARQ_IBGE = PASTA_RAW / "ibge_municipios.csv"
ARQ_RESIDENCIAL = PASTA_INTERIM / "bdgd_residencial_municipio.csv.gz"
ARQ_MANIFESTO_BDGD = PASTA_INTERIM / "bdgd_arquivos_usados.csv"

PASTA_PROCESSED = PASTA_DADOS / "processed"
PASTA_REPORTS = RAIZ / "reports"
ARQ_SERIE_CAPITAIS = PASTA_PROCESSED / "serie_capitais.csv"
ARQ_SERIE_UFS = PASTA_PROCESSED / "serie_ufs.csv"
ARQ_COMPOSICAO_UF = PASTA_PROCESSED / "composicao_uf_ano.csv"
ARQ_QUALIDADE = PASTA_REPORTS / "qualidade_preparacao.csv"
PASTA_FIGURAS = RAIZ / "figures"

# =============================================================================
# Parâmetros da coleta
# =============================================================================
# Anos de referência da BDGD. Começa em 2017: os arquivos de 2016 usam o modelo antigo (M6), em que
# as unidades consumidoras não informam o município. 2025 é o último ano publicado.
ANOS_BDGD = list(range(2017, 2026))
# Teste cego: o último ano, separado antes da exploração e avaliado uma única vez, no fim
ANO_TESTE = 2025

FOLGA_DISCO_GB = 2  # espaço livre mínimo preservado além do arquivo a baixar/extrair
PAUSA_ENTRE_CONSULTAS = 0.5  # segundos entre consultas seguidas à API da ANEEL
USER_AGENT = "cd-projeto-unidade3/1.0 (python-requests)"
URL_IBGE = (
    "https://servicodados.ibge.gov.br/api/v1/localidades/municipios?view=nivelado"
)
# Falhas esperadas ao consultar uma API: rede/HTTP (OSError, inclui requests), erro informado pela API
# (RuntimeError), JSON inválido (ValueError) ou campo ausente na resposta (KeyError)
ERROS_DE_API = (OSError, RuntimeError, ValueError, KeyError)

# Formato de todos os CSV do projeto
CSV_SEPARADOR = ","
CSV_DECIMAL = "."
CSV_CODIFICACAO = "utf-8-sig"


# =============================================================================
# Capitais (código IBGE e código ANEEL da distribuidora principal)
# =============================================================================
class Capital(NamedTuple):
    nome: str
    uf: str
    cod_ibge: str
    cod_distribuidora: int


# fmt: off
CAPITAIS = [
    Capital("Rio Branco",     "AC", "1200401",   26),
    Capital("Maceió",         "AL", "2704302",   44),
    Capital("Macapá",         "AP", "1600303",   31),
    Capital("Manaus",         "AM", "1302603", 7019),
    Capital("Salvador",       "BA", "2927408",   47),
    Capital("Fortaleza",      "CE", "2304400",   39),
    Capital("Brasília",       "DF", "5300108", 5160),
    Capital("Vitória",        "ES", "3205309",  380),
    Capital("Goiânia",        "GO", "5208707", 6072),
    Capital("São Luís",       "MA", "2111300",   37),
    Capital("Cuiabá",         "MT", "5103403",  405),
    Capital("Campo Grande",   "MS", "5002704",  404),
    Capital("Belo Horizonte", "MG", "3106200", 4950),
    Capital("Belém",          "PA", "1501402",  371),
    Capital("João Pessoa",    "PB", "2507507", 6600),
    Capital("Curitiba",       "PR", "4106902", 2866),
    Capital("Recife",         "PE", "2611606",   43),
    Capital("Teresina",       "PI", "2211001",   38),
    Capital("Rio de Janeiro", "RJ", "3304557",  382),
    Capital("Natal",          "RN", "2408102",   40),
    Capital("Porto Alegre",   "RS", "4314902", 5707),
    Capital("Porto Velho",    "RO", "1100205",  369),
    Capital("Boa Vista",      "RR", "1400100",  370),
    Capital("Florianópolis",  "SC", "4205407", 5697),
    Capital("São Paulo",      "SP", "3550308",  390),
    Capital("Aracaju",        "SE", "2800308", 6587),
    Capital("Palmas",         "TO", "1721000",   32),
]
# fmt: on
CAPITAIS_POR_IBGE = {capital.cod_ibge: capital for capital in CAPITAIS}


# =============================================================================
# Utilitários
# =============================================================================
def configurar_saida():
    """Evita erro ao imprimir caracteres que o terminal não suporta e mostra o progresso na hora."""
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace", line_buffering=True)


def br(numero, casas=0):
    """Formata um número no padrão brasileiro: br(1234.5, 1) -> '1.234,5'."""
    return f"{numero:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def formatar_bytes(n):
    """Tamanho legível: 1536 -> '1,5 KB'."""
    for unidade in ("B", "KB", "MB", "GB"):
        if n < 1024 or unidade == "GB":
            return f"{br(n, 1)} {unidade}"
        n /= 1024
    return ""


def nova_sessao():
    sessao = requests.Session()
    sessao.headers["User-Agent"] = USER_AGENT
    return sessao


def get_json(sessao, url, params=None, tentativas=4):
    """GET que devolve o JSON da resposta, com novas tentativas e espera crescente em caso de falha.
    Se a API avisar que o limite de requisições foi atingido (HTTP 429), espera o tempo pedido."""
    for tentativa in range(1, tentativas + 1):
        espera = 5 * tentativa
        try:
            resposta = sessao.get(url, params=params, timeout=60)
            if resposta.status_code == 429:
                retry_after = resposta.headers.get("Retry-After", "")
                espera = int(retry_after) if retry_after.isdigit() else 65
            resposta.raise_for_status()
            dados = resposta.json()
            if (
                isinstance(dados, dict) and "error" in dados
            ):  # o ArcGIS responde 200 com o erro
                raise RuntimeError(dados["error"])
            return dados
        except ERROS_DE_API as erro:
            if tentativa == tentativas:
                raise
            print(f"   (falha ao consultar {url}: {erro}; nova tentativa em {espera}s)")
            time.sleep(espera)
    raise RuntimeError(f"não foi possível consultar {url}")


def ler_csv(caminho, **kwargs):
    return pd.read_csv(
        caminho,
        sep=CSV_SEPARADOR,
        decimal=CSV_DECIMAL,
        encoding=CSV_CODIFICACAO,
        **kwargs,
    )


def salvar_csv(tabela, caminho):
    """Grava o CSV num arquivo temporário e só então o renomeia, para nunca deixar um CSV pela metade.

    Arquivos .csv.gz saem com gzip determinístico (mtime=0): a mesma tabela gera sempre os mesmos bytes.
    """
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_name(caminho.name + ".tmp")
    compressao = (
        {"method": "gzip", "mtime": 0} if caminho.name.endswith(".gz") else None
    )
    tabela.to_csv(
        temporario,
        index=False,
        sep=CSV_SEPARADOR,
        decimal=CSV_DECIMAL,
        encoding=CSV_CODIFICACAO,
        compression=compressao,
    )
    temporario.replace(caminho)
