"""Decisões gerenciais — causa, análise, decisão e resultado de cada decisão do time (fonte: planilha, aba Decisões).

Cada decisão aponta o gráfico do dashboard que a embasou. Caminhos citados na evidência (docs/..., Analytics/...)
viram link para o arquivo no GitHub.
"""

from __future__ import annotations

import html
import re

import pandas as pd
import streamlit as st

import config
from src.components import filters, layout, rastreio
from src.components.kpi import kpi
from src.data import decisoes as dados
from src.metrics.calculations import num

REPO = "https://github.com/fga-eps-mds/2026.2-MeasureSoftGram-DOC/blob/main/"
CAMINHO = re.compile(r"((?:docs|Analytics)/[\w./-]+\.\w+)")


ESCOPO = {
    "release": "meta de decisões da release",
    "periodo": "decisões registradas até o fim do período (a meta é acumulada); a coluna 'No período' marca as "
               "tomadas dentro dele",
}


def _evidencia(texto) -> str:
    """Texto da evidência com cada caminho de arquivo virando link."""
    t = html.escape("" if texto is None or (isinstance(texto, float) and pd.isna(texto)) else str(texto))
    return CAMINHO.sub(lambda m: f"<a href='{REPO}{m.group(1)}' target='_blank' rel='noopener'>{m.group(1)}</a>", t)


def _links(painel) -> str:
    return " · ".join(f"<a href='{u}' target='_self'>{html.escape(r)}</a>" if u else html.escape(r) for r, u in painel)


def _cartao(r) -> None:
    """Uma decisão: causa → análise → decisão → resultado, o gráfico que a embasou e a evidência."""
    meta = " · ".join(x for x in (dados.texto(r.get("data")), f"sprint {dados.texto(r.get('sprint'))}"
                                  if dados.texto(r.get("sprint")) else "", dados.texto(r.get("tipo")),
                                  dados.texto(r.get("status"))) if x)
    with st.container(border=True):
        st.markdown(f"**{html.escape(r['id'])} · {html.escape(dados.texto(r.get('indicador')) or 'Decisão')}**"
                    f"<br><span class='msg-pergunta'>{html.escape(meta)}</span>", unsafe_allow_html=True)
        partes = []
        for parte, rotulo in dados.ROTULOS.items():
            texto = html.escape(r[parte]) if r[parte] else "<i>a preencher</i>"
            if parte == "resultado" and dados.texto(r.get("criterio_de_sucesso")):
                texto += f"<br><small>Critério de sucesso: {html.escape(dados.texto(r['criterio_de_sucesso']))}</small>"
            partes.append(f"<p><b>{rotulo}.</b> {texto}</p>")
        partes.append(f"<p><b>Onde ver no dashboard:</b> {_links(r['painel']) or '<i>a preencher</i>'}</p>")
        if dados.texto(r.get("evidencia")):
            partes.append(f"<p><small><b>Evidência:</b> {_evidencia(r['evidencia'])}</small></p>")
        st.markdown("".join(partes), unsafe_allow_html=True)
        if r["faltando"]:
            st.caption("Falta preencher na aba Decisões: " + ", ".join(r["faltando"]) + ".")


def pagina():
    ctx, f = layout.estado()
    layout.titulo_pagina("Decisões gerenciais", "Decisões do time tomadas a partir dos dados: causa, análise, decisão "
                         "e resultado, cada uma com o gráfico que a embasou.", ["PLANILHA"])
    metas = config.METAS_DECISOES
    layout.menus([
        ("Decisão gerencial", "escolha do time justificada por um número do painel ou da planilha",
         "uma linha na aba Decisões: causa (contexto e dado) → análise → decisão → resultado, com o gráfico que a "
         "embasou e a evidência", [rastreio.aba("decisoes")]),
        ("Completa", "decisão com as quatro partes preenchidas e um gráfico do painel citado",
         "colunas Contexto e dado, Análise, Decisão, Resultado e Onde ver no dashboard; a página do gráfico é "
         "escrita como no menu do painel", [rastreio.aba("decisoes")]),
    ], [(f"Meta de decisões na {k}", f"≥ {v}", "config.py · METAS_DECISOES", rastreio.codigo())
        for k, v in metas.items()], fontes=["PLANILHA"])
    dec = dados.normalizar(ctx.decisoes, rastreio.PAGINAS)
    if dec.empty:
        layout.indisponivel("Nenhuma decisão registrada", "a aba Decisões está vazia ou não foi lida.")
        rastreio.aba_original("decisoes")
        return
    meta = metas.get(f["release_metas"])
    # ── recorte: período global + filtros da página ──
    dec["_data"] = pd.to_datetime(dec.get("data", pd.Series([None] * len(dec), index=dec.index)), dayfirst=True,
                                  errors="coerce")
    ini, fim = pd.Timestamp(f["periodo"][0]), pd.Timestamp(f["periodo"][1]) + pd.Timedelta(days=1)
    ate_fim = dec[dec["_data"].isna() | (dec["_data"] < fim)]
    caixa = filters.da_pagina(f, ESCOPO)
    # a meta é acumulada: a página mostra todas as decisões até o fim do período e marca as do período
    no_periodo = ate_fim.assign(no_periodo=ate_fim["_data"].isna() | (ate_fim["_data"] >= ini))
    escolhas = []
    for campo, rot in (("tipo", "Tipo"), ("status", "Status"), ("indicador", "Indicador")):
        if campo in no_periodo:
            opcoes = sorted(v for v in no_periodo[campo].dropna().astype(str).str.strip().unique() if v and v != "nan")
            sel = caixa.multiselect(rot, opcoes, key=f"dec_{campo}", placeholder="Todos")
            if sel:
                no_periodo = no_periodo[no_periodo[campo].astype(str).str.strip().isin(sel)]
                escolhas.append(f"{rot.lower()}: {', '.join(sel)}")
    st.caption(f"Recorte: {filters.resumo_ativos(f, ESCOPO)}" + (" · " + " · ".join(escolhas) if escolhas else "")
               + f" · {len(no_periodo)} decisão(ões) na página, {int(no_periodo['no_periodo'].sum())} no período · "
                 f"{len(ate_fim)} registradas até {fim - pd.Timedelta(days=1):%d/%m/%Y}")

    layout.secao("Resumo", "Quantas decisões foram registradas e quantas estão completas?", ["PLANILHA"])
    completas = int(ate_fim["completa"].sum())
    k = st.columns(3)
    with k[0]:
        kpi(f"Decisões registradas até {fim - pd.Timedelta(days=1):%d/%m}", num(len(ate_fim)), "PLANILHA",
            status=None if not meta else ("good" if len(ate_fim) >= meta else "warning"),
            nota=f"meta da {f['release_metas']}: ≥ {meta}" if meta else
            "metas: " + ", ".join(f"≥ {v} na {k}" for k, v in metas.items()), origem=[rastreio.aba("decisoes")])
    with k[1]:
        kpi("Completas", num(completas), "PLANILHA", status=None if not meta else (
            "good" if completas >= meta else "warning"),
            nota=f"de {len(ate_fim)}: causa, análise, decisão, resultado e gráfico do painel")
    with k[2]:
        kpi("Vigentes", num(int((ate_fim.get("status", pd.Series(dtype=str)) == "Vigente").sum())), "PLANILHA")

    layout.secao("Decisões", "O que motivou cada decisão, como o time analisou o dado, o que decidiu e o que "
                 "aconteceu depois?", ["PLANILHA"])
    for _, r in no_periodo.iterrows():
        _cartao(r)

    if layout.detalhes("decisoes", "Mostrar a aba Decisões completa"):
        t = no_periodo.copy()
        t["evidencia_html"] = t.get("evidencia", pd.Series([""] * len(t), index=t.index)).map(_evidencia)
        t["painel_html"] = t["painel"].map(_links)
        t["no_periodo_txt"] = t["no_periodo"].map({True: "sim", False: "não"})
        cols = {"id": "ID", "data": "Data", "no_periodo_txt": "No período", "sprint": "Sprint", "tipo": "Tipo",
                "indicador": "Indicador", "causa": "Causa (contexto e dado)", "analise": "Análise",
                "decisao": "Decisão", "evidencia_html": "Evidência", "criterio_de_sucesso": "Critério de sucesso",
                "resultado": "Resultado", "painel_html": "Onde ver no dashboard", "status": "Status"}
        html_cols = ("evidencia_html", "painel_html")
        cab = "".join(f"<th>{html.escape(v)}</th>" for c, v in cols.items() if c in t)
        corpo = "".join("<tr>" + "".join(
            f"<td>{r[c] if c in html_cols else html.escape('' if pd.isna(r[c]) else str(r[c])) or '—'}</td>"
            for c in cols if c in t) + "</tr>" for _, r in t.iterrows())
        st.markdown(f"<div class='msg-tabela'><table><thead><tr>{cab}</tr></thead><tbody>{corpo}</tbody></table></div>",
                    unsafe_allow_html=True)
        st.caption("Caminhos de arquivo na evidência abrem o arquivo no GitHub.")
    rastreio.aba_original("decisoes")
