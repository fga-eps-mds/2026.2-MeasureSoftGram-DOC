"""Metas do plano de qualidade × valor medido em cada release (TASK38.02.03).

Para cada métrica incluída no plano (``config.QRAPIDS["plano"]["metas"]`` e o portão M8), compara o valor de
R1, R2 e Atual com a meta da R3 e diz se a release atinge a meta, levando em conta o piso por repositório
(M5 e M10) e o portão por repositório (M8). Os valores vêm de ``qrapids.avaliar_releases``; nada é fixo aqui.

A análise textual é gerada a partir da mesma tabela: só descreve o que o dado mostra (quantas metas a release
atinge, o que melhorou, o que segue abaixo e onde), sem decisões gerenciais.

Sem Streamlit: a página ``pages/qualidade.py`` só desenha o que estas funções devolvem.
"""

from __future__ import annotations

import pandas as pd

import config
from src.metrics import qrapids

RELEASES = ("R1", "R2", "Atual")
ATINGE, ABAIXO, ABAIXO_PISO, REPROVA, SEM_DADO, PARCIAL = (
    "Atinge", "Abaixo da meta", "Abaixo do piso por repositório", "Portão reprovado", "Sem dado", "Parcial")
COLUNAS = ["chave", "codigo", "metrica", "fator", "tipo_meta", "operador", "meta",
           *RELEASES, *(f"situacao_{r}" for r in RELEASES), *(f"detalhe_{r}" for r in RELEASES), "variacao_R2_Atual"]
PISOS = config.QRAPIDS["plano"]["piso_por_repo"]
TOL = 1e-9   # comparação de float: 0,95 calculado como 0,9499999 continua atingindo 0,95


def _vazio(v) -> bool:
    return v is None or (not isinstance(v, str) and pd.isna(v))


def _num(v, casas=2) -> str:
    return f"{v:.{casas}f}".replace(".", ",")


def _repos_abaixo(restricoes: pd.DataFrame | None, codigo: str) -> list[tuple[str, float]]:
    if restricoes is None or restricoes.empty:
        return []
    x = restricoes[(restricoes["metrica"] == codigo) & (restricoes["situacao"] == "Abaixo do piso")]
    return [(r, float(v)) for r, v in zip(x["repositorio"], x["valor"])]


def _portao_m8(portoes: pd.DataFrame | None) -> tuple[bool | None, str]:
    if portoes is None or portoes.empty:
        return None, ""
    x = portoes[portoes["portao"].str.startswith("Mediana do test.yml")]
    if x.empty:
        return None, ""
    passa = x["passa"].iloc[0]
    return (None if _vazio(passa) else bool(passa)), str(x["detalhe"].iloc[0])


def situacao(valor, meta, operador: str = ">=", repos_abaixo=(), portao: bool | None = None,
             parcial: bool = False) -> str:
    """Situação de uma métrica numa release. Para o portão M8 (``portao`` informado), vale o resultado por repositório."""
    if _vazio(valor):
        return SEM_DADO
    if operador == "<=":   # M8: a meta é por repositório; a mediana geral sozinha não aprova
        if portao is False:
            return REPROVA
        ok = valor <= meta + TOL and portao is not False
    else:
        ok = valor >= meta - TOL
    if repos_abaixo:   # piso por repositório vale antes da média: abaixo dele é vermelho, como em qrapids._situacao
        return ABAIXO_PISO
    if parcial:
        return PARCIAL
    return ATINGE if ok else ABAIXO


def tabela(metricas: pd.DataFrame, portoes: dict, restricoes: dict, parcial_atual: bool = False) -> pd.DataFrame:
    """Uma linha por métrica do plano: meta da R3, valor e situação em R1, R2 e Atual.

    ``metricas`` é ``avaliar_releases()["metricas"]``; ``portoes`` e ``restricoes`` são dicionários
    release → tabela de ``qrapids.portoes`` / ``qrapids.restricoes_por_repo`` daquela release.
    ``parcial_atual`` marca DT como parcial enquanto a R3 não fecha.
    """
    metas = config.QRAPIDS["plano"]["metas"]
    m8 = "ci_feedback_time"
    linhas = []
    for x in metricas.itertuples():
        if x.chave not in metas and x.chave != m8:
            continue
        operador = "<=" if x.chave == m8 else ">="
        meta = config.QRAPIDS["plano"]["portao_ci_mediana_min"] if x.chave == m8 else metas[x.chave]
        linha = {"chave": x.chave, "codigo": x.codigo, "metrica": x.nome, "fator": qrapids.FATORES[x.fator][0],
                 "tipo_meta": x.tipo_meta, "operador": operador, "meta": float(meta)}
        for rel in RELEASES:
            valor = getattr(x, rel)
            valor = None if _vazio(valor) else float(valor)
            abaixo = _repos_abaixo(restricoes.get(rel), x.codigo)
            portao, detalhe_m8 = _portao_m8(portoes.get(rel)) if x.chave == m8 else (None, "")
            parcial = parcial_atual and rel == "Atual" and x.chave == "development_task_completion"
            linha[rel] = valor
            linha[f"situacao_{rel}"] = situacao(valor, meta, operador, abaixo, portao, parcial)
            linha[f"detalhe_{rel}"] = (detalhe_m8 if x.chave == m8 else
                                       "; ".join(f"{r} {_num(v)}" for r, v in abaixo))
        a, b = linha["R2"], linha["Atual"]
        linha["variacao_R2_Atual"] = None if a is None or b is None else b - a
        linhas.append(linha)
    return pd.DataFrame(linhas, columns=COLUNAS).astype({c: "object" for c in COLUNAS if c.startswith("detalhe_")})


def de_avaliacao(av: dict) -> pd.DataFrame:
    """Tabela a partir do resultado de ``qrapids.avaliar_releases``: portões e pisos recalculados por release."""
    portoes, restricoes = {}, {}
    for rel in RELEASES:
        res, rec = av["res"][rel], av["recs"][rel]
        portoes[rel] = av["portoes"] if rel == "Atual" else qrapids.portoes(res, rec)
        restricoes[rel] = av["restricoes"] if rel == "Atual" else qrapids.restricoes_por_repo(res, rec)
    fim = av["janelas"]["Atual"][1]
    return tabela(av["metricas"], portoes, restricoes, parcial_atual=fim < pd.Timestamp(config.RELEASES["R3"]))


def _rotulo(x) -> str:
    return f"{x['codigo']} {x['metrica']}"


def _valor(x, rel) -> str:
    v = x[rel]
    return _num(v, 1) + " min" if x["operador"] == "<=" else _num(v, 3)   # 3 casas: 0,988 não vira 0,99


def analise(t: pd.DataFrame) -> list[str]:
    """Parágrafos curtos descrevendo a tabela: contagem por release, avanços, o que falta e onde."""
    if t.empty:
        return []
    textos = []
    contagem = []
    for rel in RELEASES:
        sit = t[f"situacao_{rel}"]
        com_dado = int((sit != SEM_DADO).sum())
        contagem.append(f"{rel}: {int((sit == ATINGE).sum())} de {com_dado} com dado")
    textos.append(f"Metas da R3 atingidas ({len(t)} métricas do plano) · " + " · ".join(contagem) + ".")

    melhora = [x for _, x in t.iterrows() if x["situacao_Atual"] == ATINGE
               and x["situacao_R2"] not in (ATINGE, SEM_DADO)]
    if melhora:
        textos.append("Passaram a atingir a meta depois da R2: " + ", ".join(
            f"{_rotulo(x)} ({_valor(x, 'R2')} → {_valor(x, 'Atual')})" for x in melhora) + ".")

    for _, x in t.iterrows():
        s = x["situacao_Atual"]
        tend = x["variacao_R2_Atual"]
        mov = "" if tend is None or pd.isna(tend) else (
            f", estável desde a R2 ({_valor(x, 'R2')})" if abs(tend) < .005 else
            f", {'subiu' if tend > 0 else 'caiu'} desde a R2 ({_valor(x, 'R2')})")
        if s == ABAIXO:
            if x["operador"] == "<=":
                diff = x["Atual"] - x["meta"]
                textos.append(f"{_rotulo(x)} está em {_valor(x, 'Atual')}, acima do limite de {_num(x['meta'], 0)} min "
                              f"(passa {_num(diff, 1)} min){mov}.")
            else:
                falta = x["meta"] - x["Atual"]
                piso = PISOS.get(x["chave"])
                onde = (f" Abaixo do piso de {_num(piso)} por repositório: {x['detalhe_Atual']}."
                        if piso is not None and x["detalhe_Atual"] else "")
                textos.append(f"{_rotulo(x)} está em {_valor(x, 'Atual')}, abaixo da meta de {_num(x['meta'])} "
                              f"(faltam {_num(falta)}){mov}.{onde}")
        elif s == ABAIXO_PISO:
            piso = PISOS.get(x["chave"])
            piso_txt = f"do piso de {_num(piso)} " if piso is not None else "do piso "
            if x["Atual"] >= x["meta"] - TOL:
                textos.append(f"{_rotulo(x)} atinge a meta na média ({_valor(x, 'Atual')}), mas fica abaixo "
                              f"{piso_txt}por repositório em {x['detalhe_Atual']}; com isso o indicador não conta "
                              "como atingido.")
            else:
                textos.append(f"{_rotulo(x)} está em {_valor(x, 'Atual')}, abaixo da meta de {_num(x['meta'])} "
                              f"(faltam {_num(x['meta'] - x['Atual'])}){mov}, e abaixo {piso_txt}por repositório "
                              f"em {x['detalhe_Atual']}.")
        elif s == REPROVA:
            textos.append(f"{_rotulo(x)}: mediana geral de {_valor(x, 'Atual')}, mas o portão de "
                          f"{_num(x['meta'], 0)} min por repositório reprova ({x['detalhe_Atual']}).")
        elif s == PARCIAL:
            acima = "já acima" if x["Atual"] >= x["meta"] - TOL else "ainda abaixo"
            textos.append(f"{_rotulo(x)} ainda é parcial: {_valor(x, 'Atual')}, {acima} da meta de "
                          f"{_num(x['meta'])}; a release em andamento só fecha na entrega da R3.")
    sem: dict[tuple, list[str]] = {}   # releases sem dado (antes da atual) → métricas
    for _, x in t.iterrows():
        faltam = tuple(r for r in ("R1", "R2") if x[f"situacao_{r}"] == SEM_DADO)
        if faltam and x["situacao_Atual"] != SEM_DADO:
            sem.setdefault(faltam, []).append(_rotulo(x))
    for faltam, nomes in sem.items():
        textos.append(f"Sem dado na {' e na '.join(faltam)} (sem coleta nessa janela): " + ", ".join(nomes) + ".")
    return textos
