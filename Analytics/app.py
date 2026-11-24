"""MeasureSoftGram — Dashboard de Gestão de Projeto (EPS 2026.2).

Entrada do Streamlit. Aqui só acontece o que é comum a todas as páginas:
tema (IDV da documentação), carga das fontes, filtros globais, cabeçalho e
navegação. Cada página está em ``pages/`` e só desenha; coleta e tratamento
ficam em ``src/data``, cálculos em ``src/metrics`` e peças visuais em
``src/components``.

Rodar:
    pip install -r requirements.txt
    streamlit run app.py

Publicado no Streamlit Community Cloud: https://20262-measuresoftgram-doc.streamlit.app/
"""

from __future__ import annotations

import sys
from pathlib import Path

# Garante os imports de pages/ e src/ quando o app é iniciado de outra pasta (ex.: Streamlit Cloud).
sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="MeasureSoftGram — Dashboard de Gestão de Projeto", layout="wide",
                   initial_sidebar_state="expanded")

from pages import (canvas, custos, decisoes, evm, fluxo, metodologia, processo, qualidade, riscos,  # noqa: E402
                   sonar, uso_ia, visao_executiva, zenhub)
from src.components import filters, layout  # noqa: E402
from src.data import contexto  # noqa: E402

layout.aplicar_tema()
ctx = contexto.carregar()
filtros = filters.barra_lateral(ctx)
st.session_state["ctx"], st.session_state["filtros"] = ctx, filtros

def _evm_e_custos():
    """Agile EVM e Custos numa página só: o custo do time é o AC do EVM."""
    evm.pagina()
    custos.pagina(embutida=True)


def _riscos_e_decisoes():
    """Riscos e Decisões numa página só: as decisões respondem aos riscos e aos indicadores."""
    riscos.pagina()
    decisoes.pagina(embutida=True)


# Painel enxuto (26/10/2026): 8 páginas em vez de 10; Fluxo entrou em 06/11 (DA-R3.02). Custos entrou no Agile EVM e Decisões em Riscos;
# tabelas brutas e conferências ficam atrás do interruptor "Mostrar ..." de cada página.
navegacao = st.navigation({
    "Gestão": [
        st.Page(visao_executiva.pagina, title="Visão Executiva", url_path="visao-executiva",
                icon=":material/dashboard:", default=True),
        st.Page(canvas.pagina, title="Canvas Analytics", url_path="canvas", icon=":material/grid_view:"),
        st.Page(zenhub.pagina, title="Gestão ágil", url_path="zenhub", icon=":material/view_kanban:"),
        st.Page(_evm_e_custos, title="Agile EVM e custos", url_path="agile-evm",
                icon=":material/stacked_line_chart:"),
        st.Page(fluxo.pagina, title="Fluxo", url_path="fluxo", icon=":material/swap_horiz:"),
        st.Page(_riscos_e_decisoes, title="Riscos e decisões", url_path="riscos", icon=":material/warning:"),
    ],
    "Qualidade e processo": [
        st.Page(qualidade.pagina, title="Qualidade (Q-Rapids)", url_path="qualidade", icon=":material/verified:"),
        st.Page(sonar.pagina, title="Qualidade técnica", url_path="sonar", icon=":material/code:"),
        st.Page(processo.pagina, title="Integração contínua", url_path="processo", icon=":material/sync:"),
    ],
    "Referência": [
        st.Page(metodologia.pagina, title="Metodologia e Fontes", url_path="metodologia",
                icon=":material/info:"),
        st.Page(uso_ia.pagina, title="Uso de IA", url_path="uso-de-ia", icon=":material/smart_toy:"),
    ],
})
layout.cabecalho(ctx, filtros)
navegacao.run()
