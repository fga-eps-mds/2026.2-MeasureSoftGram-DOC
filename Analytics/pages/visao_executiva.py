"""Visão Executiva — situação do projeto em uma tela, com link para a página que explica cada número."""

from __future__ import annotations

import html

import altair as alt
import pandas as pd
import streamlit as st

import config
from src import theme
from src.data import contexto
from src.components import charts, filters, layout, rastreio
from src.components.kpi import kpi
from src.metrics import evolucao, resumo
from src.metrics.calculations import data_br, num, release_atual

# (tema, prefixo do indicador em resumo.indicadores, fonte)
CARTOES = [
    ("Prazo", "SPI da", "CALCULADO"), ("Custo", "CPI (custo)", "CALCULADO"),
    # Qualidade: indicadores estratégicos do plano Q-Rapids (valor contra piso e meta da R3); a cobertura
    # sozinha não representa a qualidade e vira só reserva quando os indicadores não puderem ser calculados.
    ("Entrega", "Taxa de conclusão das sprints", "ZENHUB"),
    ("Qualidade", ("Indicadores Q-Rapids na meta", "Cobertura"), "SONAR"),
    ("Riscos", "Riscos elevados", "PLANILHA"), ("Integração contínua", "Sucesso da CI (testes)", "GITHUB"),
]


ESCOPO = {
    "release": "metas e release em foco (SPI, escopo, orçamento)",
    "periodo": "situação no fim do período: Sonar até a última coleta do período, sprints e execuções de CI do "
               "período, decisões até o fim dele",
    "repos": "Sonar, Zenhub, SPI e CI só desses repositórios (custo, riscos e decisões são do time)",
    "branch": "coletas do Sonar desta branch",
}

# (indicador, título do gráfico, rótulo do eixo y)
GRAFICOS_EVOLUCAO = [
    ("Velocidade média", "Velocidade", "SP por sprint concluída"),
    ("Cobertura de testes", "Cobertura de testes", "% (média dos repositórios)"),
    ("Defeitos registrados", "Defeitos registrados", "issues de bug abertas na release"),
]


def pagina():
    ctx, f = layout.estado()
    ctx = contexto.com_recorte(ctx, f["repos"])
    filters.da_pagina(f, ESCOPO, tem_filtros=False)
    ind = resumo.indicadores(ctx, f)
    status, frase = resumo.situacao_geral(ind)
    rel_nome, entrega = release_atual(ctx.hoje)
    dias = (entrega - ctx.hoje).days
    cal = ctx.calendario
    atual = cal[(cal["inicio"] <= ctx.hoje) & (cal["fim"] >= ctx.hoje)] if cal is not None and not cal.empty else None

    layout.titulo_pagina("Visão Executiva", "O projeto em uma tela: cada cartão leva à página que explica o número.",
                         ["SONAR", "ZENHUB", "PLANILHA", "GITHUB"])
    if ctx.repos_recorte:
        layout.alerta("neutral", "Filtro de repositórios ativo (" + ", ".join(ctx.repos_recorte) + "): pontos, sprints, "
                      "velocity e SPI são só desses repositórios. Orçamento, custo e CPI são do time inteiro "
                      "(não dependem de repositório).")
    layout.menus([
        ("Status geral", "a pior situação entre os indicadores com meta", "Crítico se algum indicador é crítico; "
         "Atenção se algum está em atenção; senão Conforme", []),
        ("Cada cartão", "o indicador principal de um tema", "detalhe, fórmula e dado bruto na página indicada no "
         "cartão", []),
    ], [("Metas usadas", f["release_metas"], "release da barra lateral", None),
        ("Situação calculada em", data_br(ctx.hoje), "data de hoje", None)])

    cor = theme.cor_status(status)
    sprint = f"{atual.iloc[0]['sprint']} ({data_br(atual.iloc[0]['inicio'])} a {data_br(atual.iloc[0]['fim'])})" \
        if atual is not None and not atual.empty else "nenhuma sprint cobre hoje"
    prazo = "hoje" if dias == 0 else (f"faltam {dias} dia(s)" if dias > 0 else f"entregue há {-dias} dia(s)")
    st.markdown(f"<div class='msg-status-geral' style='--kpi-cor:{cor}'><div class='rotulo'>Status geral do projeto"
                f"</div><div class='valor' style='color:{cor}'>{theme.ROTULO_STATUS[status]}</div>"
                f"<div style='font-size:.85rem;color:{theme.INK['secondary']}'>{html.escape(frase)}</div>"
                f"<div style='font-size:.8rem;color:{theme.INK['muted']};margin-top:.4rem'>{rel_nome}: entrega "
                f"{data_br(entrega)} ({prazo}) · sprint atual: {html.escape(sprint)} · metas da "
                f"{f['release_metas']}</div></div>", unsafe_allow_html=True)

    layout.secao("Resumo por tema", "Como estamos em prazo, custo, entrega, qualidade, riscos e CI?")
    for n, (tema, prefixo, fonte) in enumerate(CARTOES):
        if n % 3 == 0:
            cols = st.columns(3)   # uma linha por vez: os cartões de cada linha ficam com a mesma altura
        prefixos = prefixo if isinstance(prefixo, tuple) else (prefixo,)   # o 1º que existir vale
        m = next((x for x in (ind[ind["indicador"].str.startswith(p)] for p in prefixos) if not x.empty),
                 ind.iloc[0:0])
        with cols[n % 3]:
            if m.empty:
                kpi(tema, None, fonte, nota="Indisponível: indicador não calculado (fonte não lida).")
                continue
            i = m.iloc[0]
            kpi(f"{tema} · {i['indicador']}", i["valor"], fonte, status=i["status"],
                nota=("Indisponível: " if i["valor"] is None else "") + str(i["leitura"]),
                origem=[(f"página {i['onde']}", rastreio.pagina(i["onde"]))])

    layout.secao("Pontos de atenção", "O que precisa de ação, em ordem de gravidade?")
    at = resumo.pontos_de_atencao(ind)
    if at.empty:
        layout.alerta("good", "Nenhum indicador crítico, em atenção ou sem dado.")
    else:
        for i in at.itertuples():
            valor = f": {i.valor}" if i.valor else ""
            layout.alerta(i.status, f"{i.indicador}{valor} — {i.leitura}", f"ver em {i.onde}",
                          link=(i.indicador, rastreio.pagina(i.onde)))

    _evolucao(ctx, f)


def _evolucao(ctx, f):
    """Evolução no semestre (TASK38.01.03): velocidade, cobertura e defeitos em R1, R2 e R3."""
    layout.secao("Evolução no semestre: R1 × R2 × R3", "Velocidade, cobertura e defeitos melhoraram de uma release "
                 "para a outra?", ["ZENHUB", "SONAR", "GITHUB"])
    ev = evolucao.calcular(ctx, f)
    tab, jan, det = ev["tabela"], ev["janelas"], ev["detalhe"]
    if tab[list(evolucao.RELEASES)].isna().all().all():
        layout.indisponivel("Evolução por release", "nenhuma fonte (Zenhub, SonarCloud, GitHub) tem dado nas janelas.")
        return
    periodo = " · ".join(f"{r}: {data_br(a)} a {data_br(b)}" for r, (a, b) in jan.items())
    cols = st.columns(len(GRAFICOS_EVOLUCAO))
    for col, (indicador, titulo, eixo) in zip(cols, GRAFICOS_EVOLUCAO):
        linha = tab[tab["indicador"] == indicador].iloc[0]
        d = pd.DataFrame({"release": list(evolucao.RELEASES),
                          "valor": [linha[r] for r in evolucao.RELEASES]}).dropna(subset=["valor"])
        with col:
            if d.empty:
                layout.indisponivel(titulo, "sem dado nas três janelas.")
                continue
            barras = (alt.Chart(d).mark_bar(size=34, cornerRadiusTopLeft=3, cornerRadiusTopRight=3,
                                            color=theme.SERIES[0])
                      .encode(x=alt.X("release:N", sort=list(evolucao.RELEASES), title=None,
                                      axis=alt.Axis(labelAngle=0)),
                              y=alt.Y("valor:Q", title=eixo),
                              tooltip=[alt.Tooltip("release:N", title="Release"),
                                       alt.Tooltip("valor:Q", title=linha["unidade"], format=",.1f")]))
            charts.mostrar(barras, titulo, linha["definicao"], altura=180)

    for frase in ev["analise"]:
        st.markdown(f"- {frase}")
    cob = det["cobertura"]
    st.caption(f"Janelas: {periodo}. Cobertura e bugs do SonarCloud na branch {det['branch']}, no último dia com coleta "
               "até o fim da janela (" + ", ".join(f"{r}: {data_br(c['dia'])}, {c['repos']} repositório(s)"
                                                    for r, c in cob.items() if c["dia"] is not None) + "). "
               "Defeitos = issues do GitHub com tipo Bug, rótulo bug ou título [BUG (todos os repositórios, sem PRs). "
               f"Entrega da R3: {data_br(config.RELEASES['R3'])}.")
    mostrar = tab.assign(**{r: [("—" if pd.isna(v) else num(float(v), 1)) for v in tab[r]] for r in evolucao.RELEASES})
    layout.tabela(mostrar.rename(columns={"dimensao": "Dimensão", "indicador": "Indicador", "unidade": "Unidade",
                                          "fonte": "Fonte", "definicao": "Definição"}),
                  "Ver a evolução em tabela")
