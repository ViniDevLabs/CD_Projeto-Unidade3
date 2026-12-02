"""Passo 1: consumo residencial de baixa tensão por município, a partir da BDGD (ANEEL).

Para cada distribuidora e ano (de 2017 a 2025, do mais recente para o mais antigo): baixa o arquivo
da BDGD, calcula o sha256, soma o consumo residencial da UCBT_tab por município e subclasse e apaga o
arquivo baixado. Um arquivo por vez: o pico de disco é o tamanho do maior arquivo (~4,2 GB). No fim,
junta tudo em data/interim/bdgd_residencial_municipio.csv.gz e registra as versões usadas, com o
sha256 e a situação de cada arquivo, em data/interim/bdgd_arquivos_usados.csv.

Uso:
    .venv/bin/python src/1_coletar_bdgd.py --listar                  # só mostra o plano
    .venv/bin/python src/1_coletar_bdgd.py                           # coleta tudo (retomável)
    .venv/bin/python src/1_coletar_bdgd.py --distribuidoras 40 --ano 2024
    .venv/bin/python src/1_coletar_bdgd.py --so-unificar             # junta o já processado
    .venv/bin/python src/1_coletar_bdgd.py --manifesto data/interim/bdgd_arquivos_usados.csv
"""

import argparse
import multiprocessing
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor

import pandas as pd

import bdgd
import config
from config import br, formatar_bytes

TENTATIVAS_EXTRACAO = 2  # cada tentativa roda num processo Python novo


def interpretar_anos(texto):
    """'2024' -> [2024]   '2023,2024' -> [2023, 2024]   '2017-2025' -> [2017, ..., 2025]"""
    anos = set()
    try:
        for parte in texto.replace(" ", "").split(","):
            if "-" in parte:
                inicio, fim = sorted(int(ano) for ano in parte.split("-"))
                anos.update(range(inicio, fim + 1))
            elif parte:
                anos.add(int(parte))
    except ValueError:
        raise argparse.ArgumentTypeError(f"ano(s) inválido(s): {texto!r}") from None
    return sorted(anos)


def interpretar_codigos(texto):
    """'40' -> [40]   '40,4248' -> [40, 4248]"""
    try:
        return [int(parte) for parte in texto.replace(" ", "").split(",") if parte]
    except ValueError:
        raise argparse.ArgumentTypeError(f"código(s) inválido(s): {texto!r}") from None


def montar_plano(args, sessao):
    """Arquivos a usar, um por distribuidora e ano: os do manifesto (--manifesto) ou os mais
    recentes do catálogo. Sem sessão (--so-unificar), usa o catálogo salvo na última coleta."""
    anos = args.ano or config.ANOS_BDGD
    if args.manifesto:
        manifesto = config.ler_csv(args.manifesto, dtype={"envio": str, "item_id": str})
        manifesto = manifesto[manifesto["ano"].isin(anos)]
        if args.distribuidoras:
            manifesto = manifesto[
                manifesto["cod_distribuidora"].isin(args.distribuidoras)
            ]
        return manifesto.sort_values(
            ["ano", "titulo"], ascending=[False, True]
        ).reset_index(drop=True)

    if sessao is None:
        catalogo = config.ler_csv(
            config.ARQ_CATALOGO_BDGD, dtype={"envio": str, "item_id": str}
        )
    else:
        catalogo = bdgd.baixar_catalogo(sessao)
        config.salvar_csv(catalogo, config.ARQ_CATALOGO_BDGD)
    return bdgd.escolher_arquivos(catalogo, anos, args.distribuidoras)


def processado(titulo):
    """Já tem o parcial ou já foi registrado como sem dados na fonte (não adianta baixar de novo)."""
    pasta = config.PASTA_BDGD_PARCIAIS
    return bdgd.caminho_parcial(pasta, titulo).exists() or bdgd.ler_registro(
        pasta, titulo
    )["status"].startswith(bdgd.SEM_DADOS)


def mostrar_plano(sessao, plano, reprocessar):
    """Lista os arquivos do plano com o tamanho dos que faltam (uma consulta à API por arquivo)."""
    print(f"\nArquivos do plano ({len(plano)}):")
    tamanhos = []
    for item in plano.to_dict("records"):
        if processado(item["titulo"]) and not reprocessar:
            texto = "já processado"
        else:
            tamanho = bdgd.tamanho_item(sessao, item["item_id"])
            tamanhos.append(tamanho or 0)
            texto = formatar_bytes(tamanho) if tamanho else "tamanho desconhecido"
        print(f"   {item['ano']}  {item['titulo']:<60} {texto}")

    por_ano = plano.groupby("ano").size().sort_index()
    total, maior = sum(tamanhos), max(tamanhos, default=0)
    livre = shutil.disk_usage(config.PASTA_BDGD_RAW).free
    print(
        f"\n   Arquivos por ano: {' · '.join(f'{ano}: {n}' for ano, n in por_ano.items())}"
    )
    print(
        f"   Plano: {len(plano)} arquivos de {plano['cod_distribuidora'].nunique()} distribuidoras"
        f" | a baixar: {len(tamanhos)} arquivos, {formatar_bytes(total)} | maior: {formatar_bytes(maior)}"
    )
    print(
        f"   Pico de disco: ~{formatar_bytes(maior)} (cada zip é apagado após a extração)"
        f" | livre: {formatar_bytes(livre)}"
    )
    if livre < maior + config.FOLGA_DISCO_GB * 1024**3:
        print(
            f"   ATENÇÃO: pouco espaço livre (são mantidos {config.FOLGA_DISCO_GB} GB de folga)."
        )


def extrair_isolado(item, arquivo_zip):
    """Agrega o consumo num processo Python novo, com até TENTATIVAS_EXTRACAO tentativas.

    Se a extração falhar (inclusive se o processo filho morrer por corrupção de memória em biblioteca
    nativa, o que chega aqui como BrokenProcessPool, um RuntimeError), tenta de novo num processo
    limpo; depois disso, lança RuntimeError só para este arquivo.
    """
    contexto = multiprocessing.get_context("spawn")
    falhas = []
    for tentativa in range(1, TENTATIVAS_EXTRACAO + 1):
        print(f"   extraindo o consumo residencial (tentativa {tentativa})...")
        try:
            with ProcessPoolExecutor(max_workers=1, mp_context=contexto) as executor:
                executor.submit(
                    bdgd.processar_arquivo_no_filho,
                    item,
                    arquivo_zip,
                    config.PASTA_BDGD_PARCIAIS,
                ).result()
            return
        except bdgd.FonteSemDados:
            raise  # o defeito está no arquivo publicado: outra tentativa daria o mesmo resultado
        except bdgd.ERROS_DE_EXTRACAO as erro:
            falhas.append(f"{type(erro).__name__}: {erro}")
            print(f"   falha na extração: {falhas[-1]}")
    raise RuntimeError(falhas[-1])


def coletar(sessao, plano, reprocessar):
    """Baixa, extrai e apaga cada arquivo pendente, um por vez. Devolve a lista de erros."""
    pendentes = [
        item
        for item in plano.to_dict("records")
        if reprocessar or not processado(item["titulo"])
    ]
    print(f"\nA processar: {len(pendentes)} de {len(plano)} arquivos.")
    erros = []
    for numero, item in enumerate(pendentes, start=1):
        titulo = item["titulo"]
        arquivo_zip = config.PASTA_BDGD_RAW / f"{titulo}.gdb.zip"
        print(f"\n[{numero}/{len(pendentes)}] {titulo}")

        tamanho = None
        try:
            tamanho = bdgd.tamanho_item(sessao, item["item_id"])
            if (
                not arquivo_zip.exists()
            ):  # um zip completo pode ter ficado de uma execução anterior
                bdgd.baixar_arquivo(sessao, item["item_id"], arquivo_zip, tamanho)
        except (OSError, RuntimeError) as erro:  # o .part fica no disco para a retomada
            print(f"\n   ERRO no download: {erro}")
            erros.append(f"{titulo}: {erro}")
            bdgd.gravar_registro(
                config.PASTA_BDGD_PARCIAIS,
                titulo,
                tamanho,
                None,
                f"erro no download: {erro}",
            )
            continue

        sha256 = None
        tamanho = arquivo_zip.stat().st_size
        try:
            sha256 = bdgd.calcular_sha256(arquivo_zip)
            esperado = item.get("sha256")  # só no modo --manifesto
            if isinstance(esperado, str) and esperado and esperado != sha256:
                print(
                    "   ATENÇÃO: o sha256 do arquivo baixado é diferente do registrado no manifesto"
                )
            extrair_isolado(item, arquivo_zip)
            status = "ok"
        except bdgd.FonteSemDados as erro:
            print(f"   ARQUIVO SEM DADOS NA FONTE (não será baixado de novo): {erro}")
            status = f"{bdgd.SEM_DADOS}: {erro}"
        except bdgd.ERROS_DE_EXTRACAO as erro:
            print(f"\n   ERRO na extração: {erro}")
            erros.append(f"{titulo}: {erro}")
            status = f"erro na extração: {erro}"
        finally:
            arquivo_zip.unlink(missing_ok=True)
            shutil.rmtree(bdgd.pasta_extraida(arquivo_zip), ignore_errors=True)
            print("   arquivo baixado apagado")
        bdgd.gravar_registro(
            config.PASTA_BDGD_PARCIAIS, titulo, tamanho, sha256, status
        )
    return erros


def mostrar_cobertura(unificado):
    """GWh, mil UCs e distribuidoras por UF e ano, para conferir a coleta com o esperado."""
    uf_do_municipio = config.ler_csv(
        config.ARQ_IBGE, dtype={"cod_ibge": str}
    ).set_index("cod_ibge")["uf"]
    cobertura = (
        unificado.assign(
            uf=lambda d: d["cod_ibge"].map(uf_do_municipio).fillna("MUN inválido"),
            gwh=lambda d: d[bdgd.MESES].sum(axis=1) / 1e6,
            mil_ucs=lambda d: d["n_ucs"] / 1e3,
        )
        .groupby(["uf", "ano"])
        .agg(
            gwh=("gwh", "sum"),
            mil_ucs=("mil_ucs", "sum"),
            distribuidoras=("cod_distribuidora", "nunique"),
        )
    )
    with pd.option_context("display.width", 200, "display.max_rows", 100):
        for coluna, titulo in [
            ("gwh", "Consumo residencial BT (GWh)"),
            ("mil_ucs", "UCs residenciais BT (mil)"),
            ("distribuidoras", "Distribuidoras com UCs na UF"),
        ]:
            print(f"\n{titulo}, por UF e ano:")
            print(cobertura[coluna].unstack("ano").round(0).astype("Int64").to_string())


def unificar(plano):
    print("\nMontando o arquivo unificado...")
    unificado = bdgd.montar_unificado(plano, config.PASTA_BDGD_PARCIAIS)
    manifesto = bdgd.montar_manifesto(plano, config.PASTA_BDGD_PARCIAIS)
    config.salvar_csv(unificado, config.ARQ_RESIDENCIAL)
    config.salvar_csv(manifesto, config.ARQ_MANIFESTO_BDGD)
    print(
        f"   {config.ARQ_RESIDENCIAL.relative_to(config.RAIZ)}: {br(len(unificado))} linhas, "
        f"{unificado['cod_ibge'].nunique()} municípios, "
        f"anos {sorted(unificado['ano'].unique().tolist())}"
    )
    sem_dados = manifesto["status"].str.startswith(bdgd.SEM_DADOS)
    situacao = (
        manifesto["status"]
        .where(manifesto["status"].isin(["ok", "pendente"]), "erro")
        .mask(sem_dados, bdgd.SEM_DADOS)
    )
    print(
        f"   {config.ARQ_MANIFESTO_BDGD.relative_to(config.RAIZ)}: {len(manifesto)} arquivos "
        f"({', '.join(f'{n} {s}' for s, n in situacao.value_counts().items())})"
    )
    mostrar_cobertura(unificado)
    if sem_dados.any():
        print(
            "\nArquivos sem dados na fonte (defeito do arquivo publicado; ficam fora das séries):"
        )
        motivos = manifesto.loc[sem_dados, "status"].str.removeprefix(
            bdgd.SEM_DADOS + ": "
        )
        for titulo, motivo in zip(
            manifesto.loc[sem_dados, "titulo"], motivos, strict=True
        ):
            print(f"   {titulo}: {motivo}")
    falhas = manifesto[situacao == "erro"]
    if not falhas.empty:
        print("\nArquivos com erro (rode de novo para tentar só estes e os pendentes):")
        for linha in falhas.itertuples(index=False):
            print(f"   {linha.titulo}: {linha.status}")


def main():
    config.configurar_saida()

    parser = argparse.ArgumentParser(
        description="Passo 1: consumo residencial por município (BDGD/ANEEL)."
    )
    parser.add_argument(
        "--listar", action="store_true", help="só mostra o que seria baixado"
    )
    parser.add_argument(
        "--ano",
        type=interpretar_anos,
        help=f"ano(s): 2024 | 2023,2024 | 2017-2025 (padrão: {config.ANOS_BDGD[0]}-{config.ANOS_BDGD[-1]})",
    )
    parser.add_argument(
        "--distribuidoras",
        type=interpretar_codigos,
        help="códigos ANEEL separados por vírgula, ex.: 40,4248 (padrão: todas)",
    )
    parser.add_argument(
        "--manifesto",
        help="CSV de manifesto: baixa exatamente os item_id registrados nele (reprodução)",
    )
    parser.add_argument(
        "--reprocessar",
        action="store_true",
        help="baixa e extrai de novo, mesmo o já processado",
    )
    parser.add_argument(
        "--so-unificar",
        action="store_true",
        help="só junta os arquivos já processados (não acessa a internet)",
    )
    args = parser.parse_args()

    config.PASTA_BDGD_RAW.mkdir(parents=True, exist_ok=True)
    config.PASTA_BDGD_PARCIAIS.mkdir(parents=True, exist_ok=True)

    if args.so_unificar:
        try:
            unificar(montar_plano(args, None))
        except (OSError, RuntimeError) as erro:
            sys.exit(f"ERRO: {erro}")
        return

    sessao = config.nova_sessao()
    try:
        if not config.ARQ_IBGE.exists():
            config.salvar_csv(bdgd.baixar_municipios_ibge(sessao), config.ARQ_IBGE)
        plano = montar_plano(args, sessao)
    except config.ERROS_DE_API as erro:
        sys.exit(f"ERRO ao consultar o catálogo: {erro}")
    if plano.empty:
        sys.exit("Nenhum arquivo da BDGD corresponde aos filtros pedidos.")

    if args.listar:
        mostrar_plano(sessao, plano, args.reprocessar)
        print("\n(--listar: nada foi baixado)")
        return

    erros = coletar(sessao, plano, args.reprocessar)
    try:
        unificar(plano)
    except RuntimeError as erro:
        print(f"\nERRO: {erro}")
    print(f"\nColeta encerrada: {len(erros)} arquivo(s) com erro nesta execução.")


if __name__ == "__main__":
    main()
