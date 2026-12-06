"""App do projeto: previsão do consumo residencial de energia nas capitais e nas UFs.

Rodar da raiz do repositório:
    .venv/bin/streamlit run app/app.py

O app só lê os CSV de data/processed/ e reports/. Cada página fica num arquivo de app/paginas/, e a
leitura dos dados, em app/dados.py.
"""

import streamlit as st

st.set_page_config(
    page_title="Consumo residencial de energia",
    page_icon=":material/bolt:",
    layout="wide",
)

pages = [
    st.Page("paginas/visao_geral.py", title="Visão geral", default=True),
    st.Page("paginas/exploracao.py", title="Exploração"),
    st.Page("paginas/series.py", title="Capitais e estados"),
    st.Page("paginas/comparacao.py", title="Comparação"),
    st.Page("paginas/qualidade.py", title="Qualidade dos dados"),
]
st.navigation(pages).run()
