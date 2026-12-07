# Previsão do consumo residencial de energia nas capitais e estados do Brasil

Projeto da 3ª unidade da disciplina IMD1151 Ciência de Dados (UFRN), trilha B (preditiva).

O projeto usa a Base de Dados Geográfica da Distribuidora (BDGD), publicada pela ANEEL, para prever o
consumo residencial mensal de energia elétrica 12 meses à frente, em dois níveis: cada uma das 27
capitais e cada uma das 27 unidades da federação.

## Integrantes

- Esdras Felipe
- Iury Fredson
- Matheus Henrique
- Vinícius César

A divisão do trabalho está em [Contribuições](#contribuições). Os slides da apresentação final estão em [`slides/apresentacao.pdf`](slides/apresentacao.pdf).

## Pergunta e trilha

**Trilha B (preditiva).** Em dezembro de um ano, prever o consumo residencial (kWh, baixa tensão) de cada mês do ano seguinte, com regressões ajustadas separadamente para cada capital e para cada UF.

- **P1.** É possível prever o consumo residencial mensal de cada capital, 12 meses à frente, com uma regressão sobre o histórico da própria capital?
- **P2.** E no nível de cada estado? A agregação deixa a previsão mais precisa?
- **P3.** Os indicadores estruturais da BDGD (UCs ativas, % de baixa renda, % com geração distribuída, ligações novas) melhoram a previsão além do histórico?

Modelos: duas referências (`DummyRegressor` com a média e a sazonal ingênua), M1 (`LinearRegression` com tendência e mês) e M2 (Ridge com o M1, o consumo do mesmo mês no último ano e os indicadores do último ano). Validação por ano, sem sorteio (2022, 2023 e 2024), e teste cego em 2025.

## Dados

- **Fonte:** BDGD da ANEEL, no [portal de dados abertos](https://dadosabertos-aneel.opendata.arcgis.com). É o cadastro anual que cada distribuidora envia à agência.
- **Versão usada:** o arquivo anual (referência 31/12) de todas as distribuidoras, de 2017 a 2025, com o envio mais recente disponível em 02/12/2026: 845 arquivos de 110 distribuidoras, cerca de 260 GB.
  - O manifesto [`data/interim/bdgd_arquivos_usados.csv`](data/interim/bdgd_arquivos_usados.csv) registra o identificador, o envio, o tamanho, o sha256 e a situação de cada arquivo.
  - 841 arquivos foram lidos. Os outros 4 (RGE 2018, Coprel 2017 e 2018, Coopera 2025) foram publicados sem UCs residenciais utilizáveis. Eles ficam registrados no manifesto como `sem dados na fonte`.
  - O catálogo completo do portal naquela data está em [`data/raw/catalogo_bdgd_aneel.csv`](data/raw/catalogo_bdgd_aneel.csv).
- **O que é lido:** só a tabela `UCBT_tab` (UCs de baixa tensão), só as UCs residenciais e só as colunas de município, subclasse, situação, data de conexão, geração distribuída e energia mensal. Nenhum dado pessoal é lido ou guardado.
- **Municípios e UFs:** API de localidades do IBGE, com cópia em [`data/raw/ibge_municipios.csv`](data/raw/ibge_municipios.csv).
- **Tabelas da análise:** [`data/processed/serie_capitais.csv`](data/processed/serie_capitais.csv) e [`data/processed/serie_ufs.csv`](data/processed/serie_ufs.csv), uma linha por unidade e mês (2.916 em cada).
- **Dicionário de dados e regras de qualidade:** [`data/processed/dicionario_dados.md`](data/processed/dicionario_dados.md).
- **Relatório de qualidade:** [`reports/qualidade_preparacao.csv`](reports/qualidade_preparacao.csv).

## Como reproduzir

O projeto usa Python 3.14 e o [uv](https://docs.astral.sh/uv/). Todos os comandos rodam na raiz do repositório.

1. **Ambiente:**

   ```bash
   uv venv
   uv pip sync requirements.txt
   ```

2. **Coleta (opcional; levou cerca de 6 horas com uma conexão de 20 MB/s).** O agregado da coleta já está versionado em `data/interim/bdgd_residencial_municipio.csv.gz`; refazer a coleta só é necessário para conferir a origem. Para baixar exatamente as versões do manifesto:

   ```bash
   .venv/bin/python src/1_coletar_bdgd.py --manifesto data/interim/bdgd_arquivos_usados.csv
   ```

   A coleta baixa um arquivo por vez, calcula o sha256, agrega as UCs residenciais por município e subclasse e apaga o arquivo baixado. O pico de uso do disco é o maior arquivo (cerca de 4,5 GB, mais 2 GB de folga). Ela é retomável: rodar de novo processa só o que falta ou falhou. Para uma coleta longa, use o `tmux` e impeça a suspensão do computador:

   ```bash
   tmux new -s coleta
   systemd-inhibit --what=sleep:idle:handle-lid-switch --why="Coleta BDGD" .venv/bin/python src/1_coletar_bdgd.py --manifesto data/interim/bdgd_arquivos_usados.csv 2>&1 | tee -a data/raw/bdgd/coleta.log
   ```

   Outras opções: `--listar` (só mostra o plano), `--ano 2024`, `--distribuidoras 40,4248` e `--reprocessar`. Sem `--manifesto`, a coleta usa o envio mais recente do catálogo atual do portal.

3. **Juntar os arquivos processados** (não acessa a internet):

   ```bash
   .venv/bin/python src/1_coletar_bdgd.py --so-unificar
   ```

4. **Preparar as séries** das capitais e das UFs:

   ```bash
   .venv/bin/python src/2_preparar_series.py
   ```

5. **Modelagem e validação:**

   ```bash
   .venv/bin/python src/3_modelar.py
   .venv/bin/python src/3_modelar.py --teste
   ```

   Sem `--teste`, o script roda só a validação (2022–2024) e os coeficientes do M1 (até 2024), sem ler 2025. A opção `--teste` avalia 2025 uma única vez, com o `alpha` travado na validação.

6. **Análise dos resultados e figuras dos slides:**

   ```bash
   .venv/bin/python src/4_analisar_resultados.py
   .venv/bin/python src/5_gerar_figuras.py
   ```

   O primeiro confere as métricas publicadas a partir das previsões e roda os testes pareados (só imprime, sem gravar arquivos). O segundo grava em `figures/` as figuras usadas nos slides, sem ajustar modelos.

7. **Notebooks** (do início ao fim):

   ```bash
   .venv/bin/jupyter nbconvert --execute --inplace notebooks/*.ipynb
   ```

8. **App em Streamlit:**

   ```bash
   .venv/bin/streamlit run app/app.py
   ```

   O app só lê os CSV de `data/processed/` e `reports/` e tem cinco páginas:

   - **Visão geral:** a pergunta, os dados, como ler as métricas e a tabela de resultados (validação e teste cego).
   - **Exploração:** a sazonalidade por região e por unidade, o crescimento anual e quanto do consumo da UF fica na capital (só dados de treino).
   - **Capitais e estados:** a série de cada unidade, com os meses inválidos, as previsões, o erro por ano (validação e teste) e os indicadores por ano.
   - **Comparação:** o ranking do MAPE e a comparação capital × UF, na validação ou no teste cego.
   - **Qualidade dos dados:** os meses válidos, as regras aplicadas e a composição das UFs.

   Enquanto a modelagem não gera as métricas, as páginas mostram uma prévia com a referência sazonal. O ano de teste (2025) só aparece depois que o teste cego é avaliado.

**Conferência da reprodução:** as saídas são determinísticas (linhas ordenadas, arredondamento fixo e gzip sem data). Rodar a preparação duas vezes deve dar o mesmo `sha256sum`:

```bash
.venv/bin/python src/2_preparar_series.py && sha256sum data/processed/*.csv reports/qualidade_preparacao.csv
```

## Notebooks

Na ordem de leitura:

1. [`notebooks/01_problema_dados_preparacao.ipynb`](notebooks/01_problema_dados_preparacao.ipynb): problema, dados e preparação.
2. [`notebooks/02_exploracao.ipynb`](notebooks/02_exploracao.ipynb): exploração (só com os dados de treino, até 2024).
3. [`notebooks/03_modelagem.ipynb`](notebooks/03_modelagem.ipynb): método e validação (só com os dados de treino, até 2024).
4. [`notebooks/04_resultados.ipynb`](notebooks/04_resultados.ipynb): resultados, limitações, conclusão e contribuições.

## Principais resultados

MAPE mediano (%) das unidades avaliadas. A validação reúne cada unidade e ano de 2022 a 2024; o teste cego (2025) foi avaliado uma única vez, com o `alpha` da Ridge travado na validação.

| Modelo | Validação, capitais | Validação, UFs | Teste 2025, capitais | Teste 2025, UFs |
| --- | ---: | ---: | ---: | ---: |
| Referência: média (`DummyRegressor`) | 12,72 | 15,68 | 17,19 | 21,03 |
| Referência sazonal (mesmo mês do último ano válido) | 7,97 | 7,86 | 4,81 | 5,24 |
| M1: tendência e mês (`LinearRegression`) | **6,87** | **6,21** | **4,70** | **4,70** |
| M2: M1 e indicadores (Ridge, `alpha = 10`) | 7,69 | 6,50 | 9,40 | 7,18 |

- **P1 (capitais):** sim, com erro mediano de 4,7% em 2025, 12 meses à frente. Na validação, o M1 erra menos que a referência sazonal (Wilcoxon pareado com ajuste de Holm: p = 0,024 nas capitais e 0,0002 nas UFs). No teste, os dois empatam (p = 0,79 e 0,39): o consumo desacelerou em 2025 depois da alta de 2023 e 2024, o que favorece a referência sazonal.
- **P2 (UFs):** depende. Em 2025, o M1 tem o mesmo MAPE mediano nos dois níveis, e a UF erra menos que a capital em 14 dos 27 pares.
- **P3 (indicadores):** não. O M2 superou o M1 nas UFs na validação de 2024, mas ficou pior que ele no teste (p ajustado = 0,018 nas capitais e 0,005 nas UFs). O efeito isolado dos indicadores ainda precisa de uma ablação.
- **Maiores erros em 2025:** Macapá e o Amapá, com só 3 anos de histórico e crescimento de 23% e 24% ao ano, que a tendência do M1 projetou para 2025; e Porto Alegre, com um salto de 12,5% no consumo em 2025.

Os testes, os erros por unidade e por região e a discussão completa estão no notebook 04.

## Limitações

As limitações dos dados estão no [dicionário de dados](data/processed/dicionario_dados.md#limitações-conhecidas). As principais são:

- o ciclo de faturamento;
- a geração distribuída (o consumo faturado é líquido);
- as UCs desligadas e as trocas de titular;
- as mudanças na composição das UFs;
- a defasagem da publicação da BDGD;
- os erros da fonte. Os arquivos sem dados, o ano repetido de RO em 2022 e o caso do Amazonas em 2019 estão registrados no relatório de qualidade, assim como os indicadores mal preenchidos.

Dos modelos e da avaliação:

- a tendência linear do M1 extrapola mal séries curtas (Macapá e Amapá) e mudanças de ritmo do consumo;
- o M2 aprende com poucos anos e com indicadores anuais que mudam aos saltos (por exemplo, a baixa renda em 2022);
- 2025 é o único ano de teste, e as unidades compartilham choques (clima, tarifas), então a inferência é exploratória;
- a BDGD de um ano só é publicada meses depois: emitir a previsão em dezembro supõe acesso aos dados da distribuidora;
- em dezembro de 2025, Curitiba e o PR têm cerca do dobro do consumo dos outros meses do ano. O pico foi mantido pela regra de qualidade e não foi corrigido depois de ver o teste; ele aumenta o erro de 2025 de todos os modelos nessas duas unidades.

## Contribuições

- **Vinícius César:** coleta da BDGD, preparação das séries e regras de qualidade, dicionário de dados, notebook 01, base do app em Streamlit, figuras e slides.
- **Matheus Henrique:** protocolo de avaliação (`src/avaliacao.py`), exploração (notebook 02) e página Exploração do app.
- **Esdras Felipe:** modelagem e validação (`src/3_modelar.py`), escolha do `alpha`, avaliação única do teste cego de 2025 e notebook 03.
- **Iury Fredson:** conferência das saídas da modelagem, testes pareados e análise dos erros (`src/4_analisar_resultados.py`) e notebook 04.

## Estrutura do repositório

```text
data/raw/           catálogo da BDGD e lista de municípios do IBGE
data/interim/       agregado da coleta e manifesto dos arquivos usados
data/processed/     séries das capitais e das UFs, composição das UFs e dicionário de dados
app/                app em Streamlit (app.py, dados.py e uma página por arquivo em paginas/)
notebooks/          um notebook por tópico
reports/            relatório de qualidade e saídas da modelagem (validação, teste, previsões e coeficientes)
src/                scripts do pipeline (config.py, bdgd.py e de 1_coletar_bdgd.py a 5_gerar_figuras.py)
                    e o protocolo de avaliação (avaliacao.py)
figures/            figuras usadas nos slides (geradas por src/5_gerar_figuras.py)
slides/             apresentação final (PDF)
```
