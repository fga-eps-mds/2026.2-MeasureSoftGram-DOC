"""Decisões gerenciais da aba Decisões da planilha, no formato causa → análise → decisão → resultado.

Colunas da aba (o título vira chave por ``planilha.ler``): ID, Data, Sprint, Tipo, Indicador, Contexto e dado
(a causa), Análise, Decisão, Evidência, Critério de sucesso, Resultado, Onde ver no dashboard e Status.
"Onde ver no dashboard" lista, separados por ";", os gráficos que embasaram a decisão, cada um como
"Página › bloco", com a página escrita como em ``rastreio.PAGINAS``.
"""

from __future__ import annotations

import pandas as pd

PARTES = {"causa": "contexto_e_dado", "analise": "analise", "decisao": "decisao", "resultado": "resultado"}
ROTULOS = {"causa": "Causa", "analise": "Análise", "decisao": "Decisão", "resultado": "Resultado"}
SEPARADOR_PAINEL = "›"


def texto(valor) -> str:
    return "" if valor is None or (isinstance(valor, float) and pd.isna(valor)) else str(valor).strip()


def links_painel(valor, paginas: dict[str, str]) -> list[tuple[str, str | None]]:
    """[(rótulo, link da página)] de cada gráfico citado; página que não existe no painel fica sem link."""
    saida = []
    por_nome = {nome.lower(): url for nome, url in paginas.items()}
    for item in texto(valor).split(";"):
        item = item.strip()
        if item:
            pagina = item.split(SEPARADOR_PAINEL)[0].strip().lower()
            saida.append((item, por_nome.get(pagina)))
    return saida


def normalizar(dec: pd.DataFrame, paginas: dict[str, str]) -> pd.DataFrame:
    """Uma linha por decisão, com as quatro partes, os links do painel e o que falta preencher.

    Sem ID na aba, a decisão recebe #1, #2... na ordem da aba (D1, D2... são os IDs do decisoes.mdx).
    ``faltando`` lista as partes vazias e "onde ver no dashboard" quando nenhum gráfico citado existe no painel.
    """
    if dec is None or dec.empty:
        return pd.DataFrame()
    d = dec.reset_index(drop=True).copy()
    ids = d["id"].map(texto) if "id" in d else pd.Series([""] * len(d))
    d["id"] = [i or f"#{n}" for n, i in enumerate(ids, 1)]
    for parte, coluna in PARTES.items():
        d[parte] = d[coluna].map(texto) if coluna in d else ""
    d["painel"] = (d["onde_ver_no_dashboard"] if "onde_ver_no_dashboard" in d else pd.Series([""] * len(d))
                   ).map(lambda t: links_painel(t, paginas))
    d["faltando"] = [[ROTULOS[p].lower() for p in PARTES if not r[p]]
                     + ([] if any(u for _, u in r["painel"]) else ["onde ver no dashboard"]) for _, r in d.iterrows()]
    d["completa"] = d["faltando"].map(lambda f: not f)
    return d
