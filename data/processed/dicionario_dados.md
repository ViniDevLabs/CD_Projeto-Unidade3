# Dicionário de dados

Este documento é o contrato das tabelas usadas na análise: o que cada coluna significa, em que unidade está e quais regras de qualidade foram aplicadas. As tabelas são geradas pelos scripts de `src/` e não devem ser editadas à mão.

## Fonte e versão

- **Consumo de energia:** Base de Dados Geográfica da Distribuidora (BDGD), publicada pela ANEEL no portal de dados abertos (`dadosabertos-aneel.opendata.arcgis.com`).
  - Usa o arquivo anual (referência 31/12) de **todas as distribuidoras**, de **2017 a 2025**, com o envio mais recente de cada distribuidora e ano: 845 arquivos de 110 distribuidoras.
  - O manifesto `data/interim/bdgd_arquivos_usados.csv` registra o identificador (`item_id`), o envio, o tamanho e o **sha256** de cada arquivo usado.
  - O catálogo completo do portal, consultado em 02/12/2026, está em `data/raw/catalogo_bdgd_aneel.csv`.
- **Tabela lida:** `UCBT_tab`, a das unidades consumidoras (UCs) de baixa tensão. Quase todo o consumo residencial está nela (nas capitais, a média tensão tem cerca de 0,1% do kWh residencial). O alvo é, portanto, o **consumo residencial em baixa tensão**.
- **Municípios e UFs:** API de localidades do IBGE (5.571 municípios), com cópia em `data/raw/ibge_municipios.csv`.
- **Período:** de 2017-01 a 2025-12. A BDGD de 2016 usa um modelo antigo, em que as UCs não informam o município.

## Formato dos arquivos

Todos os CSV usam vírgula como separador, ponto como separador decimal e codificação UTF-8 com BOM (`utf-8-sig`). Os códigos do IBGE devem ser lidos como texto, para não perder zeros:

```python
series = pd.read_csv("data/processed/serie_capitais.csv", dtype={"cod_ibge": str})
```

| Arquivo | Linhas | Uma linha por |
| --- | --- | --- |
| `data/processed/serie_capitais.csv` | 2.916 | capital × mês (27 × 108) |
| `data/processed/serie_ufs.csv` | 2.916 | UF × mês (27 × 108) |
| `data/processed/composicao_uf_ano.csv` | variável | UF × ano × distribuidora |
| `reports/qualidade_preparacao.csv` | variável | regra de qualidade × nível |
| `data/interim/bdgd_residencial_municipio.csv.gz` | variável | arquivo da BDGD × município × subclasse |
| `data/interim/bdgd_arquivos_usados.csv` | 845 | arquivo da BDGD (distribuidora × ano) |

## Séries mensais: `serie_capitais.csv` e `serie_ufs.csv`

As duas tabelas têm as mesmas colunas, com duas a mais na das UFs. Todas as unidades aparecem em todos os 108 meses: um mês sem dado ou inválido continua na tabela, com `valido = False` e o motivo.

### Identificação

| Coluna | Tipo | Descrição |
| --- | --- | --- |
| `cod_ibge` | texto | código IBGE: do município (7 dígitos) nas capitais; da UF (2 dígitos) nas UFs |
| `nome` | texto | nome da capital ou da UF |
| `uf` | texto | sigla da UF |
| `regiao` | texto | região do Brasil (IBGE) |
| `data` | texto | mês no formato `AAAA-MM` |
| `ano` | inteiro | ano |
| `mes` | inteiro | mês, de 1 a 12 |

O Distrito Federal tem um único município: a série de Brasília é igual à do DF.

### Alvo e indicadores do próprio ano

| Coluna | Tipo | Unidade | Descrição |
| --- | --- | --- | --- |
| `kwh` | decimal | kWh | **alvo**: consumo residencial em baixa tensão faturado no mês, somando todas as distribuidoras; vazio quando o mês é inválido |
| `kwh_bruto` | decimal | kWh | o mesmo valor antes das regras de qualidade, para conferência (não usar como alvo) |
| `ucs` | inteiro | UCs | UCs residenciais cadastradas no ano, inclusive as desligadas |
| `ucs_ativas` | inteiro | UCs | UCs residenciais ativas (`SIT_ATIV = AT`) em 31/12 |
| `pct_baixa_renda` | decimal | % | UCs em subclasses de baixa renda (todas as `RE*`, exceto `RE1` e `RE`), em % de `ucs` |
| `pct_gd` | decimal | % | UCs com código de geração distribuída (`CEG_GD`, ou `CEG` até 2020), em % de `ucs` |
| `taxa_ligacoes` | decimal | % | UCs com data de conexão (`DAT_CON`) no próprio ano, em % de `ucs`; inclui trocas de titularidade |
| `n_distribuidoras` | inteiro | | só nas UFs: distribuidoras com ao menos uma UC residencial na UF no ano |
| `pct_kwh_atribuido` | decimal | % | só nas UFs: parte do kWh do ano com código de município inválido, atribuída à UF predominante da distribuidora |

Os indicadores (`ucs` a `taxa_ligacoes`) são anuais: repetem-se nos 12 meses e ficam vazios quando o ano é inválido. Um indicador fora da faixa plausível também fica vazio, só ele e só naquele ano (ver [Indicadores fora da faixa plausível](#indicadores-fora-da-faixa-plausível)). Eles só são conhecidos no fim do ano. Por isso, **não servem como preditores do próprio ano**; para isso existem as colunas `_ref`.

### Referências (preditores conhecidos em dezembro do ano anterior)

| Coluna | Tipo | Unidade | Descrição |
| --- | --- | --- | --- |
| `kwh_ref` | decimal | kWh | `kwh` do mesmo mês no último ano anterior em que esse mês é válido |
| `anos_desde_ref` | inteiro | anos | distância até o ano de `kwh_ref` (1 = ano anterior; 2 = o ano anterior era inválido) |
| `ucs_ativas_ref` | inteiro | UCs | `ucs_ativas` do último ano anterior em que ele está preenchido |
| `pct_baixa_renda_ref` | decimal | % | `pct_baixa_renda` do último ano anterior em que ele está preenchido |
| `pct_gd_ref` | decimal | % | `pct_gd` do último ano anterior em que ele está preenchido |
| `taxa_ligacoes_ref` | decimal | % | `taxa_ligacoes` do último ano anterior em que ele está preenchido |

No primeiro ano de cada unidade, as referências ficam vazias. Não há imputação.

### Qualidade e conjunto

| Coluna | Tipo | Descrição |
| --- | --- | --- |
| `valido` | booleano | `True` se o mês pode ser usado como alvo |
| `motivo` | texto | vazio se o mês é válido; senão, `sem_arquivo`, `erro_na_fonte`, `ano_repetido`, `mes_zerado` ou `queda_drastica` (ver abaixo) |
| `conjunto` | texto | `treino` (2017 a 2024) ou `teste` (2025, o teste cego, avaliado uma única vez no fim) |

## Regras de qualidade

As regras são aplicadas na ordem abaixo. Quando mais de uma vale para o mesmo mês, fica o motivo que aparece primeiro.

| Motivo | Nível | Regra | Justificativa |
| --- | --- | --- | --- |
| `sem_arquivo` | ano | a distribuidora principal da unidade (a que atende a capital) não tem arquivo da BDGD no ano | o portal não tem o arquivo (por exemplo, AC, AM, RO e RR antes de 2019; AP antes de 2022; MG em 2019) |
| `sem_arquivo` | ano, só UFs | falta uma distribuidora que tinha 1% ou mais das UCs da UF no ano anterior **e** as UCs da UF caem mais de 5% | o total da UF ficaria incompleto; sem a queda, a ausência indica fusão ou incorporação e o ano é mantido (fica registrado no relatório) |
| `erro_na_fonte` | ano | a unidade não aparece no arquivo da sua distribuidora, ou as UCs ou o kWh do ano ficam fora de 50%–200% da **mediana da unidade nos anos de treino** (2017–2024) | detecta arquivos com códigos de município errados ou incompletos; a mediana de vários anos não é afetada por um ano ruim, e o ano de teste não entra nela |
| `erro_na_fonte` | ano | o arquivo da distribuidora principal está na lista `ERROS_IDENTIFICADOS` de `src/2_preparar_series.py` | erros achados na inspeção que as regras automáticas não separam dos anos normais; cada caso tem a sua evidência no código e no relatório (hoje, só Amazonas Energia 2019, ver as limitações) |
| `ano_repetido` | ano | os 12 meses diferem menos de 1%, somados, dos do ano anterior | o arquivo repete a energia do ano anterior; entre os anos normais, a menor diferença é de 1,7% |
| `mes_zerado` | mês | kWh do mês ≤ 0 | na coleta, energia ausente vira 0 na soma; consumo zero de uma cidade ou UF inteira não é real (nulo mascarado) |
| `queda_drastica` | mês | kWh do mês abaixo de 50% da **mediana dos meses válidos do mesmo ano** | meses quase zerados na fonte; a sazonalidade nunca chega a esse ponto, e os picos são mantidos |

Outros cuidados:

- **Sem imputação:** um mês inválido fica vazio. Para a referência (`kwh_ref`), usa-se o último ano válido anterior.
- **Por que as regras não comparam só com o passado:** quando o primeiro ano de uma série tem erro, ele viraria a referência dos anos seguintes. É o que acontece com Teresina: 2017 não tem município preenchido e 2018 tem cerca de 1/15 do consumo normal. Comparados só com o passado, 2018 seria aceito e de 2019 em diante tudo seria rejeitado. As duas comparações usadas também não usam o ano de teste para julgar os anos de treino: a anual usa a mediana dos anos de treino, e a mensal usa só o próprio ano.
- **Ano repetido:** o ano válido é o anterior (o original); o repetido fica inválido. Sem isso, a sazonal ingênua acertaria o ano repetido quase sem erro.
- **Código de município de 6 dígitos:** é convertido para o de 7 na coleta (os 6 primeiros dígitos já identificam o município).
- **Código de município inválido** (vazio ou de preenchimento, como `0000035`): a linha fica fora das capitais. Na UF, ela é atribuída à UF onde a distribuidora tem mais consumo naquele arquivo (ou nos outros anos, se o arquivo inteiro não tem município). A fração aparece em `pct_kwh_atribuido`.

### Indicadores fora da faixa plausível

Um indicador fora da faixa abaixo fica vazio naquele ano, sem invalidar o kWh. São campos da BDGD vazios ou mal preenchidos em algumas distribuidoras e anos. As faixas são fixas, e não aprendidas dos dados.

| Indicador | Faixa plausível | O que indica um valor fora dela |
| --- | --- | --- |
| `ucs_ativas` | mais de 50% das UCs | `SIT_ATIV` mal preenchido (Goiânia 2025: 0,5% das UCs ativas) |
| `pct_baixa_renda` | mais de 0,1% | a subclasse não separa a baixa renda (algumas dezenas de UCs numa capital, enquanto os anos seguintes da mesma capital têm de 14% a 41%) |
| `pct_gd` | mais de 0% e até 50% | `CEG` vazio (nenhuma GD numa capital inteira) ou preenchido em todas as UCs (100% em Belém, Fortaleza e Rio de Janeiro em 2017) |
| `taxa_ligacoes` | mais de 0% e até 50% | `DAT_CON` vazio ou regravado num recadastramento (97,7% das UCs de Teresina "ligadas" em 2023) |

O valor de `_ref` passa a ser o do último ano em que o indicador está preenchido.

### Relatório de qualidade

O relatório `reports/qualidade_preparacao.csv` traz quantos meses cada regra invalidou e em quais unidades, e os indicadores esvaziados. Ele também registra o que foi mantido: picos acima de 150% da mediana do ano, distribuidoras ausentes sem queda de UCs, kWh atribuído pela distribuidora e UC-meses com kWh negativo. Por fim, lista os erros identificados na inspeção e os arquivos sem dados na fonte.

## Como usar nas análises

- **Alvo:** `np.log(kwh)` nas linhas com `valido == True`. A previsão volta à escala original com `np.exp`.
- **Preditores do mês `m` do ano `Y`:** a tendência (meses desde 2017-01), o mês do ano, `log(kwh_ref)` e as colunas `_ref`. Os indicadores do próprio ano não podem ser usados, porque só são conhecidos no fim de `Y`.
- **Teste cego:** as linhas com `conjunto == "teste"` (2025) ficam fora da exploração e da escolha dos modelos.
- **Validação:** por ano, sem sorteio: treina com os anos anteriores a `Y` e prevê `Y`.

## Tabelas auxiliares

### `composicao_uf_ano.csv`

| Coluna | Descrição |
| --- | --- |
| `uf`, `ano` | UF e ano |
| `cod_distribuidora`, `distribuidora` | código ANEEL e nome da distribuidora (do nome do arquivo da BDGD) |
| `ucs` | UCs residenciais de baixa tensão da distribuidora na UF |
| `kwh` | kWh residencial do ano da distribuidora na UF |
| `kwh_mun_invalido` | parte de `kwh` com código de município inválido, atribuída à UF |

### `qualidade_preparacao.csv`

| Coluna | Descrição |
| --- | --- |
| `nivel` | `capitais`, `ufs` ou `coleta` |
| `regra` | motivo de invalidade ou situação registrada |
| `acao` | `mês inválido`, `indicador vazio`, `mantido`, `erro_na_fonte` (erro identificado na inspeção) ou `fora das séries` (arquivo sem dados na fonte) |
| `meses` | meses afetados (nos indicadores, meses com o indicador vazio; nos kWh negativos, UC-meses; nas linhas da coleta que já aparecem em outra regra, 0) |
| `casos` | unidades e anos (ou meses) afetados, separados por `;` |

### `bdgd_residencial_municipio.csv.gz` (agregado da coleta)

Uma linha por arquivo da BDGD × município × subclasse residencial. Quem não quiser baixar os arquivos da BDGD (cerca de 260 GB) começa a análise por esta tabela.

| Coluna | Descrição |
| --- | --- |
| `ano`, `cod_distribuidora`, `distribuidora`, `arquivo_bdgd` | arquivo de origem |
| `cod_ibge` | código IBGE do município (7 dígitos); vazio se o código da BDGD é inválido |
| `mun_valido` | `True` se o código foi reconhecido na lista do IBGE |
| `mun_bruto` | código como veio na BDGD, só quando inválido |
| `clas_sub` | subclasse residencial (`RE1` comum; `RE2`–`RE6` e, nos arquivos antigos, `REBP`, `REBR`, `REQU` e `REMU` são baixa renda) |
| `n_ucs` | UCs |
| `n_ativas` | UCs com `SIT_ATIV = AT` |
| `n_com_consumo` | UCs com consumo no ano maior que zero |
| `n_com_gd` | UCs com código de geração distribuída |
| `n_ligadas_no_ano` | UCs com `DAT_CON` no ano do arquivo |
| `kwh_01` a `kwh_12` | kWh faturado em cada mês (`ENE_01` a `ENE_12`; energia ausente conta como 0) |
| `kwh_ano_com_gd` | kWh do ano das UCs com geração distribuída |
| `n_uc_mes_negativo` | UC-meses com energia negativa |

Uma coluna ausente no arquivo deixa o indicador correspondente vazio.

### `bdgd_arquivos_usados.csv` (manifesto)

| Coluna | Descrição |
| --- | --- |
| `ano`, `cod_distribuidora`, `distribuidora` | distribuidora e ano |
| `titulo`, `versao`, `envio` | nome do arquivo no portal, versão do modelo da BDGD (M10, V10, V11) e data do envio |
| `item_id`, `link` | identificador e endereço do arquivo no portal |
| `tamanho_bytes`, `sha256` | tamanho e hash do zip baixado |
| `status` | `ok`; `sem dados na fonte: <motivo>` quando o arquivo publicado não tem UCs residenciais utilizáveis (ele fica fora das séries e a coleta não o baixa de novo); ou a descrição do erro |

## Limitações conhecidas

- **Ciclo de faturamento:** `ENE_xx` é a energia faturada no mês, que soma leituras de ciclos diferentes, e não o consumo do mês civil.
- **Geração distribuída:** quem tem painel solar compensa parte da energia; o consumo faturado é líquido, então o crescimento da GD reduz o kWh medido.
- **UCs:** `ucs` inclui UCs desligadas, e `taxa_ligacoes` inclui trocas de titular (em Natal, em 2024, 16% das UCs estavam desligadas e 14% tinham conexão no próprio ano).
- **Composição das UFs:** cooperativas e permissionárias entram na BDGD em anos diferentes (há mais arquivos a partir de 2022); `n_distribuidoras` e a tabela de composição mostram essas mudanças.
- **Defasagem da publicação:** a BDGD do ano `Y` é publicada durante o ano `Y+1`. Prever o ano `Y` em dezembro de `Y−1` com os dados de `Y−1` supõe o acesso aos dados da própria distribuidora.
- **Arquivos sem dados na fonte:** 4 dos 845 arquivos não têm UCs residenciais utilizáveis, e o portal não tem outro envio deles:
  - **RGE 2018:** o arquivo está truncado (113.601 linhas, contra mais de 1 milhão nos outros anos) e não tem município nem subclasse. Por isso a UF RS fica `sem_arquivo` em 2018.
  - **Coprel 2017 e 2018:** a subclasse vem `0` em 24.881 UCs e não há classe residencial, nem pelo grupo tarifário.
  - **Coopera 2025:** a tabela `UCBT_tab` está vazia.

  Coprel e Coopera têm menos de 1% das UCs das suas UFs, então RS 2017 e SC 2025 continuam válidos. O relatório de qualidade lista os quatro arquivos.
- **Amazonas Energia 2019 (erro identificado):** 16% das UCs residenciais de Manaus, todas marcadas como ativas, não têm consumo no ano; de 2020 a 2025, são de 0,2% a 2,4%. O kWh fica 35% abaixo da mediana, com as UCs a 94% dela, e salta 53% em 2020, com 10% a mais de UCs. Por isso Manaus e AM ficam `erro_na_fonte` em 2019. Nenhuma regra automática separa esse caso: o mesmo indicador passa de 10% no Rio de Janeiro e no Pará em anos normais.
- **Energisa RO 2022 (ano repetido):** a energia de 2022 repete a de 2021 (0,1% de diferença). Porto Velho e RO ficam `ano_repetido` em 2022. Cooperativas pequenas também repetem anos (Coprel 2020, Chesp 2024, Cetril 2024 e outras), mas elas têm menos de 1% do consumo das UFs, que continuam válidas.
- **Indicadores parciais nas UFs:** quando só uma parte das distribuidoras da UF preenche um campo, o indicador da UF fica baixo, mas dentro da faixa plausível:
  - `pct_baixa_renda`: PB de 2017 a 2019 (0,16% a 0,18%) e MS em 2018 e 2019 (0,5% a 0,7%).
  - `pct_gd`: SE em 2017 e 2018 (0,43% e 0,47%, contra 0,09% em 2019).
  - `pct_gd` em 2025, no teste: RS (2,0%, contra 5,4% em 2024) e SP (1,5%, contra 2,2%).
- **Tarifa Social automática:** a partir de 2022, a inclusão na Tarifa Social passou a ser automática para as famílias do CadÚnico. Isso aparece como um salto real de `pct_baixa_renda` (Brasília: de 1,4% em 2021 para 7,0% em 2022).
- **`taxa_ligacoes` entre distribuidoras:** cada distribuidora regrava `DAT_CON` em situações diferentes (troca de titular, recadastramento). Por isso, o nível desse indicador não é comparável entre unidades, só a sua variação dentro de uma mesma unidade.
- **Republicação:** a ANEEL pode publicar um novo envio de um arquivo; o manifesto registra a versão usada.
