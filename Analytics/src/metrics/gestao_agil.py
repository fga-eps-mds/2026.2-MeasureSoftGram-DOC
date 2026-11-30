"""Gestão ágil orientada a evidências: planejado × realizado por Story, com rastreabilidade.

Tudo aqui parte de duas saídas já calculadas e testadas:

* ``velocity.calculate_velocity`` — por sprint: o planejado congelado na planning
  (``planned_estimates``), o concluído (``completed_ids``) e o escopo;
* ``agile.universo_issues`` — por issue: título, link, tipo, épico, status, datas.

A função central, :func:`stories_por_sprint`, abre cada sprint em uma linha por
Story (issue pontuável), e todo número agregado da página sai da soma dessas
linhas. Assim qualquer total pode ser rastreado até as issues:
Release → Sprint → Épico → Story → SP → status → resultado.

Regras (as mesmas da velocity, para os totais baterem):

* **Planejada** = estava na sprint ao fim da janela de planning; SP planejado =
  estimativa daquele momento (a do evento de entrada, ou a atual para quem já
  estava na sprint no início, porque o Zenhub não guarda a antiga).
* **Realizada** = fechada dentro da sprint (até o prazo de fechamento), estando
  nela; SP realizado = estimativa atual.
* **Adicionada** = entrou depois da janela de planning; **removida** = saiu antes
  do fim sem ter sido concluída; **levada** = não concluída e presente na sprint
  seguinte.

Nada é estimado: estimativa ausente vale 0 SP e é sinalizada.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from src.metrics import velocity as vel

BRT = timezone(timedelta(hours=-3))

PLANEJADA_CONCLUIDA = "Planejada e concluída"
PLANEJADA_NAO_CONCLUIDA = "Planejada, não concluída"
ADICIONADA_CONCLUIDA = "Adicionada depois da planning e concluída"
ADICIONADA_NAO_CONCLUIDA = "Adicionada depois da planning, não concluída"
REMOVIDA = "Removida da sprint"
EM_ANDAMENTO = "Sprint em andamento"
RESULTADOS = [PLANEJADA_CONCLUIDA, PLANEJADA_NAO_CONCLUIDA, ADICIONADA_CONCLUIDA, ADICIONADA_NAO_CONCLUIDA, REMOVIDA]

# limites das análises qualitativas (interpretação, não regra de negócio)
LIMITE_DIFERENCA = 0.30        # |realizado − planejado| ÷ planejado
LIMITE_OVERCOMMIT = 1.30       # planejado ÷ velocity média das sprints anteriores
LIMITE_VARIACAO_VELOCITY = 0.50
LIMITE_CONCENTRACAO = 0.50     # parcela do SP nas 20% maiores stories
LIMITE_ESCOPO = 0.20           # SP adicionado ÷ SP planejado


def _dt(v):
    return vel._dt(v)


def _num(v) -> float:
    try:
        return 0.0 if v is None or pd.isna(v) else float(v)
    except (TypeError, ValueError):
        return 0.0


def _local(ts):
    return None if ts is None or pd.isna(ts) else pd.Timestamp(ts).tz_convert(BRT).tz_localize(None)


# ───────────────────────── linhas Story × Sprint ─────────────────────────

COLUNAS = ["release", "sprint", "sprint_nome", "sprint_status", "sprint_inicio", "sprint_fim", "epico", "epico_url",
           "issue",
           "numero", "repositorio", "titulo", "url", "tipo", "planejada", "sp_planejado", "concluida", "sp_realizado",
           "sp_atual", "sem_estimativa_na_planning", "sem_estimativa", "adicionada", "entrou_em", "removida", "saiu_em", "levada_para",
           "resultado", "status_atual", "pipeline", "criada_em", "concluida_em", "responsavel", "pessoas", "release_da_issue",
           "issue_id", "sprint_id", "ordem_sprint"]


def stories_por_sprint(snap: dict | None, sprints: pd.DataFrame, universo: pd.DataFrame,
                       regras: vel.Regras | None = None) -> pd.DataFrame:
    """Uma linha por (sprint iniciada, Story pontuável que passou por ela)."""
    regras = regras or vel.Regras()
    if not snap or sprints is None or sprints.empty:
        return pd.DataFrame(columns=COLUNAS)
    issues = snap.get("issues", {})
    por_id = {s["sprint_id"]: s for s in snap.get("sprints", [])}
    info = universo.set_index("issue_id") if universo is not None and not universo.empty else pd.DataFrame()
    ordem = sprints.sort_values("start_date").reset_index(drop=True)
    linhas = []
    for n, r in enumerate(ordem.itertuples()):
        s = por_id.get(r.sprint_id)
        if s is None or r.status == vel.STATUS_FUTURA:
            continue
        eventos = sorted(s.get("scope_changes") or [], key=lambda e: e.get("effective_at") or "")
        iniciais = vel.membros_iniciais(s, issues)
        planejadas = r.planned_estimates if isinstance(r.planned_estimates, dict) else None
        concluidas = set(r.completed_ids or [])
        escopo = set(r.scope_ids or []) | set(planejadas or {}) | concluidas
        inicio, fim = r.start_date, r.end_date
        corte = r.planning_cutoff if r.planning_cutoff is not None and not pd.isna(r.planning_cutoff) else inicio
        ate = r.count_until if r.count_until is not None and not pd.isna(r.count_until) else fim
        no_fim = set(vel.membros_em(eventos, fim, iniciais)) if fim is not None else set(s.get("issue_ids") or [])
        for iid in sorted(escopo):
            i = issues.get(iid) or {}
            evs = [e for e in eventos if e.get("issue_id") == iid]
            entradas = [_dt(e["effective_at"]) for e in evs if e.get("action") == "ISSUE_ADDED"]
            saidas = [_dt(e["effective_at"]) for e in evs if e.get("action") == "ISSUE_REMOVED"]
            planejada = planejadas is not None and iid in planejadas
            concluida = iid in concluidas
            adicionada = (not planejada) and any(x is not None and x > corte for x in entradas)
            entrou = inicio if iid in iniciais else (min(entradas) if entradas else None)
            removida = (not concluida) and iid not in no_fim and bool(saidas)
            if concluida:
                resultado = PLANEJADA_CONCLUIDA if planejada else ADICIONADA_CONCLUIDA
            elif removida:
                resultado = REMOVIDA
            elif r.status == vel.STATUS_ANDAMENTO:
                resultado = EM_ANDAMENTO
            else:
                resultado = PLANEJADA_NAO_CONCLUIDA if planejada else ADICIONADA_NAO_CONCLUIDA
            est_atual = i.get("estimate")
            est_plan = planejadas.get(iid) if planejada else None
            m = info.loc[iid] if iid in info.index else {}
            g = (lambda c, d=None: m.get(c, d) if isinstance(m, dict) else (m[c] if c in m.index else d))
            linhas.append({
                "release": r.release_name or "Sem release", "sprint": r.sprint_label, "sprint_nome": r.sprint_name,
                "sprint_status": r.status, "sprint_inicio": inicio, "sprint_fim": fim,
                "epico": g("epico", "Sem épico"), "epico_url": g("epico_url"), "issue": f"{i.get('repository', '')}#{i.get('number', '')}",
                "numero": i.get("number"), "repositorio": i.get("repository"), "titulo": i.get("title"),
                "url": i.get("url"), "tipo": i.get("issue_type"), "planejada": planejada,
                "sp_planejado": _num(est_plan) if planejada else None,
                "concluida": concluida, "sp_realizado": _num(est_atual) if concluida else None,
                "sp_atual": est_atual, "sem_estimativa_na_planning": planejada and est_plan is None,
                "sem_estimativa": est_atual is None,
                "adicionada": adicionada, "entrou_em": entrou, "removida": removida,
                "saiu_em": max(x for x in saidas if x is not None) if removida else None, "levada_para": None,
                "resultado": resultado, "status_atual": g("situacao"), "pipeline": g("pipeline", i.get("pipeline")),
                "criada_em": pd.to_datetime(g("created_at"), utc=True, errors="coerce"),
                "concluida_em": _dt(i.get("closed_at")) if i.get("state") == "CLOSED" else None,
                "responsavel": g("responsavel"), "pessoas": g("pessoas") or ["Não coletado"],
                "release_da_issue": g("release"),
                "issue_id": iid, "sprint_id": r.sprint_id, "ordem_sprint": n,
                "_ate": ate})
    df = pd.DataFrame(linhas)
    if df.empty:
        return pd.DataFrame(columns=COLUNAS)
    # levada: não concluída (nem removida) e presente na sprint seguinte
    por_sprint = df.groupby("ordem_sprint")["issue_id"].apply(set).to_dict()
    rotulo = df.drop_duplicates("ordem_sprint").set_index("ordem_sprint")["sprint"].to_dict()
    for idx, x in df.iterrows():
        prox = x["ordem_sprint"] + 1
        if not x["concluida"] and not x["removida"] and x["issue_id"] in por_sprint.get(prox, set()):
            df.at[idx, "levada_para"] = rotulo[prox]
    return df.drop(columns="_ate")[COLUNAS]


# ───────────────────────── agregados ─────────────────────────

def _por_grupo(df: pd.DataFrame, chaves: list[str], func) -> pd.DataFrame:
    """``groupby(chaves).apply(func)`` sem depender da versão do pandas.

    ``include_groups`` só existe a partir do pandas 2.2; no 2.1 ou anterior ele quebra. ``func`` recebe o
    grupo e a tupla da chave e devolve um dict; as chaves viram colunas.
    """
    linhas = []
    for chave, x in df.groupby(chaves, dropna=False, sort=True):
        chave = chave if isinstance(chave, tuple) else (chave,)
        linhas.append({**dict(zip(chaves, chave)), **func(x, chave)})
    return pd.DataFrame(linhas)


def resumo_por_sprint(linhas: pd.DataFrame) -> pd.DataFrame:
    """Planejado × realizado por sprint, somando as linhas (é o que a velocity mostra)."""
    if linhas is None or linhas.empty:
        return pd.DataFrame()
    chaves = ["ordem_sprint", "sprint", "sprint_nome", "release", "sprint_status", "sprint_inicio", "sprint_fim"]
    out = _por_grupo(linhas, chaves, lambda x, _: {
        "stories_planejadas": int(x["planejada"].sum()),
        "sp_planejado": x["sp_planejado"].sum(min_count=1),
        "stories_concluidas": int(x["concluida"].sum()),
        "sp_realizado": x["sp_realizado"].fillna(0).sum(),
        "sp_realizado_do_plano": x.loc[x["planejada"], "sp_realizado"].fillna(0).sum(),
        "sp_realizado_fora_do_plano": x.loc[~x["planejada"], "sp_realizado"].fillna(0).sum(),
        "stories_adicionadas": int(x["adicionada"].sum()),
        "sp_adicionado": x.loc[x["adicionada"], "sp_atual"].map(_num).sum(),
        "stories_removidas": int(x["removida"].sum()),
        "sp_removido": x.loc[x["removida"], "sp_atual"].map(_num).sum(),
        "stories_levadas": int(x["levada_para"].notna().sum()),
        "sem_estimativa_na_planning": int(x["sem_estimativa_na_planning"].sum()),
        "sem_estimativa": int(x["sem_estimativa"].sum()),
    })
    out["diferenca"] = out["sp_realizado"] - out["sp_planejado"]
    out["taxa"] = out.apply(lambda r: r["sp_realizado"] / r["sp_planejado"] * 100
                            if r["sp_planejado"] and not pd.isna(r["sp_planejado"]) else None, axis=1)
    return out.sort_values("ordem_sprint").reset_index(drop=True)


def resumo_por_release(por_sprint: pd.DataFrame) -> pd.DataFrame:
    if por_sprint is None or por_sprint.empty:
        return pd.DataFrame()
    g = por_sprint.groupby("release", sort=False).agg(
        sprints=("sprint", lambda s: ", ".join(s)), sp_planejado=("sp_planejado", lambda s: s.sum(min_count=1)),
        sp_realizado=("sp_realizado", "sum"), stories_planejadas=("stories_planejadas", "sum"),
        stories_concluidas=("stories_concluidas", "sum")).reset_index()
    g["diferenca"] = g["sp_realizado"] - g["sp_planejado"]
    g["taxa"] = g.apply(lambda r: r["sp_realizado"] / r["sp_planejado"] * 100 if r["sp_planejado"] else None, axis=1)
    return g


def hierarquia(linhas: pd.DataFrame) -> pd.DataFrame:
    """Release → Sprint → Épico com planejado, realizado e as stories de cada nó."""
    if linhas is None or linhas.empty:
        return pd.DataFrame()
    g = _por_grupo(linhas, ["ordem_sprint", "release", "sprint", "epico"], lambda x, k: {
        "epico_link": [(k[3], x["epico_url"].iloc[0] if isinstance(x["epico_url"].iloc[0], str) else None)],
        "stories": len(x), "sp_planejado": x["sp_planejado"].sum(min_count=1),
        "sp_realizado": x["sp_realizado"].fillna(0).sum(), "issues": _lista(x)})
    return g.sort_values(["ordem_sprint", "sp_realizado"], ascending=[True, False]).drop(columns="ordem_sprint")


def tendencia(por_sprint: pd.DataFrame, minimo: int = 3) -> dict:
    """Inclinação (SP por sprint) da velocity nas sprints concluídas, por mínimos quadrados."""
    c = por_sprint[por_sprint["sprint_status"] == vel.STATUS_CONCLUIDA] if por_sprint is not None and \
        not por_sprint.empty else pd.DataFrame()
    if len(c) < minimo:
        return {"valor": None, "motivo": f"exige {minimo} sprints concluídas (há {len(c)})"}
    x = pd.Series(range(len(c)), dtype=float)
    y = c["sp_realizado"].reset_index(drop=True).astype(float)
    inclinacao = ((x - x.mean()) * (y - y.mean())).sum() / ((x - x.mean()) ** 2).sum()
    sentido = "subindo" if inclinacao > 0.5 else ("caindo" if inclinacao < -0.5 else "estável")
    return {"valor": float(inclinacao), "sentido": sentido, "n": len(c)}


def entregas_no_tempo(linhas: pd.DataFrame) -> pd.DataFrame:
    """SP realizados por dia de conclusão (Brasília), com o acumulado."""
    c = linhas[linhas["concluida"]].copy() if linhas is not None and not linhas.empty else pd.DataFrame()
    if c.empty:
        return pd.DataFrame(columns=["dia", "sp", "stories", "acumulado"])
    c["dia"] = c["concluida_em"].map(lambda t: _local(t).normalize())
    d = c.groupby("dia").agg(sp=("sp_realizado", "sum"), stories=("issue", "count")).reset_index()
    d["acumulado"] = d["sp"].cumsum()
    return d


def planejado_no_tempo(por_sprint: pd.DataFrame) -> pd.DataFrame:
    """SP planejados e realizados por sprint, posicionados na data de início (para o eixo de tempo)."""
    if por_sprint is None or por_sprint.empty:
        return pd.DataFrame()
    d = por_sprint.copy()
    d["inicio"] = d["sprint_inicio"].map(lambda t: _local(t).normalize())
    return d


# ───────────────────────── tempo e escopo por release ─────────────────────────

def datas_planejadas(snap: dict | None) -> dict[str, pd.Timestamp]:
    """Entrega planejada de cada release: a data final da Release no Zenhub ou, nos nomes do plano, a do plano."""
    datas = {nome: pd.Timestamp(d) for nome, d in vel.ENTREGAS_PLANO}
    for r in (snap or {}).get("releases") or []:
        if r.get("end_on"):
            datas[r["release_name"]] = pd.Timestamp(r["end_on"])
    return datas


def _local_serie(s: pd.Series) -> pd.Series:
    """Datas (UTC ou com fuso) no horário de Brasília, sem fuso; ausente vira NaT."""
    return pd.to_datetime(s, utc=True).dt.tz_convert(BRT).dt.tz_localize(None)


def _soma(x: pd.DataFrame, coluna: str) -> float:
    return float(x[coluna].map(_num).sum())


def escopo_por_release(linhas: pd.DataFrame, datas: dict, hoje: pd.Timestamp) -> pd.DataFrame:
    """Planejado × concluído de cada release, contando cada story uma vez no semestre.

    Planejado = stories planejadas pela primeira vez numa sprint da release, com a estimativa daquela planning
    (somar o planejado das sprints contaria de novo a story levada de uma sprint ou release para a outra). Cada uma
    termina concluída até a entrega (fechada até o fim do dia planejado, horário de Brasília), concluída depois
    (atraso em dias corridos) ou aberta. Herdadas = stories planejadas de novo nas sprints da release, mas planejadas
    pela primeira vez numa release anterior: ficam fora do planejado desta e aparecem à parte. Fora do plano =
    stories que passaram pelas sprints da release sem estar planejadas em nenhuma. Release sem story planejada fica
    com o planejado vazio: o histórico de escopo dessas sprints não existe.
    """
    if linhas is None or linhas.empty:
        return pd.DataFrame()
    ordenadas = linhas.sort_values("ordem_sprint")
    primeira = ordenadas[ordenadas["planejada"]].drop_duplicates("issue_id").set_index("issue_id")["release"]
    saida = []
    for rel, x in ordenadas.groupby("release", sort=False):
        data = datas.get(rel)
        planejadas = x[x["planejada"]].drop_duplicates("issue_id")      # em ordem de sprint: fica a primeira planning
        da_release = planejadas["issue_id"].map(primeira) == rel
        plan, herdadas = planejadas[da_release], planejadas[~da_release]
        fora = x[~x["issue_id"].isin(planejadas["issue_id"])].drop_duplicates("issue_id")
        fechada = _local_serie(plan["concluida_em"])
        limite = data + pd.Timedelta(days=1) if data is not None else None
        no_prazo = fechada.notna() & (fechada < limite) if limite is not None else fechada.notna()
        depois = fechada.notna() & ~no_prazo
        atraso = (fechada[depois].dt.normalize() - data).dt.days if limite is not None else pd.Series(dtype=float)
        h_fechada = _local_serie(herdadas["concluida_em"])
        h_no_prazo = h_fechada.notna() & (h_fechada < limite) if limite is not None else h_fechada.notna()
        sp_plan, sp_no_prazo = _soma(plan, "sp_planejado"), _soma(plan[no_prazo], "sp_planejado")
        saida.append({
            "release": rel, "sprints": ", ".join(dict.fromkeys(x["sprint"])), "data_planejada": data,
            "encerrada": data is not None and hoje > data,
            "stories_planejadas": len(plan), "sp_planejado": sp_plan if not planejadas.empty else None,
            "stories_no_prazo": int(no_prazo.sum()), "sp_no_prazo": sp_no_prazo,
            "stories_depois": int(depois.sum()), "sp_depois": _soma(plan[depois], "sp_planejado"),
            "atraso_mediano": float(atraso.median()) if not atraso.empty else None,
            "ultima_conclusao": fechada[depois].max() if depois.any() else None,
            "stories_abertas": int(fechada.isna().sum()), "sp_aberto": _soma(plan[fechada.isna()], "sp_planejado"),
            "stories_herdadas": len(herdadas), "sp_herdado": _soma(herdadas, "sp_planejado"),
            "sp_herdado_no_prazo": _soma(herdadas[h_no_prazo], "sp_planejado"),
            "stories_fora": len(fora), "sp_fora": _soma(fora, "sp_atual"),
            "sp_entregue": _soma(x, "sp_realizado"),
            "taxa_no_prazo": sp_no_prazo / sp_plan * 100 if sp_plan else None,
            "issues_depois": _lista(plan[depois]), "issues_abertas": _lista(plan[fechada.isna()]),
            "issues_herdadas": _lista(herdadas),
        })
    return pd.DataFrame(saida)


TAG_VERSAO = r"^v\d+\.\d+\.\d+$"   # tag de release; rc e branches ficam de fora
TOLERANCIA_ENTREGA = 7             # dias depois da data planejada em que a tag ainda é a entrega da release
ANTECEDENCIA_ENTREGA = 3           # tag publicada mais cedo que isso (dias) é de release intermediária


def tags_de_versao(runs: pd.DataFrame, sonar: pd.DataFrame | None = None) -> pd.DataFrame:
    """Quando cada repositório publicou cada tag de versão: a primeira evidência dela nas duas fontes.

    ``runs`` (``github.carregar_runs``): execução de workflow na tag. ``sonar`` (agregado de ``sonar.carregar_sonar``):
    ``.json`` que o metrics.yml grava na tag, com a hora UTC no nome. As fontes se completam: a coleta de runs guarda
    só as execuções mais recentes de cada repositório, e nem toda tag tem ``.json`` do metrics.yml.
    """
    colunas = ["repositorio", "tag", "publicada_em", "dia"]
    partes = []
    for df, col in ((runs, "criado_em"), (sonar, "coleta")):
        if df is None or df.empty or not {"repositorio", "branch", col} <= set(df.columns):
            continue
        x = df[df["branch"].fillna("").astype(str).str.match(TAG_VERSAO)]
        partes.append(x[["repositorio", "branch"]].assign(publicada_em=pd.to_datetime(x[col], utc=True)))
    if not partes:
        return pd.DataFrame(columns=colunas)
    t = (pd.concat(partes, ignore_index=True).groupby(["repositorio", "branch"], as_index=False)["publicada_em"].min()
         .rename(columns={"branch": "tag"}))
    t["dia"] = _local_serie(t["publicada_em"]).dt.normalize()
    return t.sort_values("publicada_em").reset_index(drop=True)[colunas]


def entregas_por_release(tags: pd.DataFrame, datas: dict, releases: list[str], hoje: pd.Timestamp) -> pd.DataFrame:
    """Entrega planejada × real de cada release, pelas tags de versão dos repositórios.

    Cada tag vai para a primeira release cuja data planejada + ``TOLERANCIA_ENTREGA`` dias não fica antes do dia da
    tag. Tag publicada mais de ``ANTECEDENCIA_ENTREGA`` dias antes da data planejada é de release intermediária; as
    outras são a entrega, e a data real é a da primeira delas. Desvio = data real − data planejada, em dias corridos
    (positivo = atraso). Repositório sem tag = tem tag de versão em alguma release, mas não na entrega desta.
    """
    ordem = sorted(((r, datas[r]) for r in releases if datas.get(r) is not None), key=lambda p: p[1])
    t = tags.copy() if tags is not None else pd.DataFrame(columns=["repositorio", "tag", "publicada_em", "dia"])
    destino = [next(((r, d) for r, d in ordem if dia <= d + pd.Timedelta(days=TOLERANCIA_ENTREGA)), (None, None))
               for dia in t["dia"]]
    t["release"] = [r for r, _ in destino]
    t["entrega"] = [d is not None and dia >= d - pd.Timedelta(days=ANTECEDENCIA_ENTREGA)
                    for (_, d), dia in zip(destino, t["dia"])]
    universo = set(t["repositorio"])
    saida = []
    for rel in releases:
        data = datas.get(rel)
        e, i = t[(t["release"] == rel) & t["entrega"]], t[(t["release"] == rel) & ~t["entrega"]]
        real = e["dia"].min() if not e.empty else None
        sem_tag = universo - set(e["repositorio"]) if real is not None else set()
        saida.append({
            "release": rel, "data_planejada": data, "data_real": real,
            "desvio_dias": (real - data).days if real is not None and data is not None else None,
            "encerrada": data is not None and hoje > data, "repos_com_tag": e["repositorio"].nunique(),
            "repos_sem_tag": sorted(str(r).split("-")[-1] for r in sem_tag),
            "intermediarias": [(dia, x["repositorio"].nunique()) for dia, x in i.groupby("dia")],
        })
    return pd.DataFrame(saida)


LIMITE_NO_PRAZO = 0.80             # parcela do SP planejado concluída até a entrega para o escopo ter seguido o plano


def _sp_txt(v) -> str:
    v = _num(v)
    return (f"{v:.0f}" if v.is_integer() else f"{v:.1f}".replace(".", ",")) + " SP"


def _dia_txt(d) -> str:
    return f"{pd.Timestamp(d):%d/%m}"


def _tempo_txt(r, e) -> str:
    """Data planejada × real de uma release (``r`` de ``escopo_por_release``, ``e`` de ``entregas_por_release``)."""
    if r.data_planejada is None or pd.isna(r.data_planejada):
        return "sem data de entrega planejada"
    t = f"entrega planejada para {_dia_txt(r.data_planejada)}"
    if e is not None and not pd.isna(e["data_real"]):
        d = int(e["desvio_dias"])
        t += (f"; tags publicadas em {_dia_txt(e['data_real'])} em {e['repos_com_tag']} repositório(s)"
              + (f" (sem tag: {', '.join(e['repos_sem_tag'])})" if e["repos_sem_tag"] else "")
              + (", no dia planejado" if d == 0 else f", {abs(d)} dia(s) {'depois' if d > 0 else 'antes'}"))
    elif r.encerrada:
        t += "; nenhuma tag de versão publicada para ela"
    else:
        t += "; tags ainda não publicadas"
    if e is not None and e["intermediarias"]:
        t += "; release intermediária em " + ", ".join(f"{_dia_txt(d)} ({n} repositório(s))"
                                                      for d, n in e["intermediarias"])
    return t


def _escopo_txt(r) -> str:
    """Destino das stories planejadas de uma release (``r`` de ``escopo_por_release``)."""
    if r.sp_planejado is None or pd.isna(r.sp_planejado):
        return (f"Planejado indisponível: o Zenhub não tem o histórico de escopo das sprints da release ({r.sprints}); "
                f"{r.stories_fora} story(ies) ({_sp_txt(r.sp_fora)}) passaram por elas e {_sp_txt(r.sp_entregue)} "
                "foram entregues dentro da release.")
    t = (f"Das {r.stories_planejadas} stories planejadas ({_sp_txt(r.sp_planejado)}), {_sp_txt(r.sp_no_prazo)}"
         + (f" ({r.taxa_no_prazo:.0f}%)" if r.taxa_no_prazo is not None and not pd.isna(r.taxa_no_prazo) else "")
         + (" foram concluídos até a entrega" if r.encerrada else " já foram concluídos"))
    if r.stories_depois:
        t += (f", {_sp_txt(r.sp_depois)} depois (atraso mediano de {r.atraso_mediano:.0f} dias, última conclusão em "
              f"{_dia_txt(r.ultima_conclusao)})")
    t += f" e {_sp_txt(r.sp_aberto)} seguem abertos." if r.stories_abertas else " e nenhum segue aberto."
    if r.stories_herdadas:
        t += (f" Além delas, {r.stories_herdadas} story(ies) ({_sp_txt(r.sp_herdado)}) foram herdadas de releases "
              f"anteriores e contam lá; {_sp_txt(r.sp_herdado_no_prazo)} delas foram concluídos nesta release.")
    if r.stories_fora:
        t += f" {r.stories_fora} story(ies) ({_sp_txt(r.sp_fora)}) entraram fora do plano."
    return t


def analise_tempo_escopo(escopo: pd.DataFrame, entregas: pd.DataFrame) -> list[str]:
    """Uma frase por release (data e escopo) e a leitura das releases encerradas, tiradas das duas tabelas."""
    if escopo is None or escopo.empty:
        return []
    ent = entregas.set_index("release") if entregas is not None and not entregas.empty else pd.DataFrame()
    frases = [f"{r.release}: {_tempo_txt(r, ent.loc[r.release] if r.release in ent.index else None)}. {_escopo_txt(r)}"
              for r in escopo.itertuples()]
    enc = escopo[escopo["encerrada"]]
    if enc.empty:
        return frases
    fechadas = ent.loc[ent.index.intersection(enc["release"])] if not ent.empty else ent
    atrasadas = [rel for rel, x in fechadas.iterrows() if pd.isna(x["data_real"]) or x["desvio_dias"] > 0]
    if fechadas.empty:
        datas = "não há tag de versão para comparar as datas."
    elif atrasadas:
        datas = f"a publicação atrasou ou não aconteceu em {', '.join(atrasadas)}."
    else:
        datas = "as tags saíram na data planejada em todas as releases encerradas."
    com_plano = enc[enc["sp_planejado"].notna()]
    total = com_plano["sp_planejado"].map(_num).sum()
    if not total:
        return frases + [f"Leitura: {datas} O escopo planejado não pode ser comparado (sem histórico de escopo)."]
    parte = com_plano["sp_no_prazo"].sum() / total
    if parte >= LIMITE_NO_PRAZO:
        return frases + [f"Leitura: {datas} {parte:.0%} do escopo planejado foi concluído até a entrega."]
    return frases + [
        f"Leitura: {datas} Só {parte:.0%} dos SP planejados nas releases encerradas foram concluídos até a entrega"
        + (": o que atrasou foi a conclusão das US, não a publicação." if not (atrasadas or fechadas.empty) else ".")]


# ───────────────────────── burndown ─────────────────────────

def burndown(snap: dict, sprint: pd.Series, regras: vel.Regras | None = None,
             agora: datetime | None = None, filtro_issue=None) -> dict:
    """Trabalho restante ao fim de cada dia da sprint, só com dados do histórico.

    Escopo em cada momento = issues pontuáveis na sprint pelo ``scopeChange`` (quem já
    estava no início + entradas − saídas), com a estimativa do evento de entrada (ou
    a atual para quem já estava). Feito = issue da velocity fechada até aquele momento.
    Restante = escopo − feito. Ideal = planejado da planning até 0 no último dia.
    """
    regras = regras or vel.Regras()
    agora = agora or datetime.now(timezone.utc)
    s = next((x for x in snap.get("sprints", []) if x["sprint_id"] == sprint["sprint_id"]), None)
    if s is None or sprint["start_date"] is None or sprint["end_date"] is None:
        return {"dados": pd.DataFrame(), "motivo": "sprint sem datas de início e fim"}
    issues = snap.get("issues", {})
    pais = vel.ids_com_filhas(issues, regras)
    eventos = s.get("scope_changes") or []
    iniciais = vel.membros_iniciais(s, issues)
    concluidas = set(sprint["completed_ids"] or [])
    inicio, fim = sprint["start_date"], sprint["end_date"]
    ate = sprint.get("count_until") if sprint.get("count_until") is not None else fim
    planejado = sprint.get("planned_story_points")
    dia0 = _local(inicio).normalize()
    ultimo = _local(fim - timedelta(seconds=1)).normalize()
    dias = pd.date_range(dia0, ultimo, freq="D")
    linhas = []
    for k, d in enumerate(dias):
        momento = min((d + pd.Timedelta(days=1)).tz_localize(BRT).tz_convert("UTC").to_pydatetime(), ate)
        if d == ultimo:
            momento = ate            # o último dia vai até o prazo de fechamento
        if momento > agora:
            real = None
            escopo_sp = None
        else:
            membros = vel.membros_em(eventos, min(momento, fim), iniciais)
            membros = {i: v for i, v in membros.items() if vel.pontuavel(issues.get(i), regras, pais)
                       and (filtro_issue is None or filtro_issue(issues.get(i)))}
            # concluída que já saiu da sprint pelo histórico ainda conta como feita
            feitos = {i for i in concluidas if (issues.get(i) or {}).get("closed_at")
                      and _dt(issues[i]["closed_at"]) <= momento}
            escopo = {**{i: _num(v) for i, v in membros.items()},
                      **{i: _num((issues.get(i) or {}).get("estimate")) for i in feitos}}
            escopo_sp = sum(escopo.values())
            real = escopo_sp - sum(_num((issues.get(i) or {}).get("estimate")) for i in feitos)
        ideal = None
        if planejado is not None and not pd.isna(planejado):
            ideal = planejado * (1 - k / max(len(dias) - 1, 1))
        linhas.append({"dia": d, "ideal": ideal, "restante": real, "escopo": escopo_sp})
    return {"dados": pd.DataFrame(linhas), "motivo": None, "inicio": dia0, "fim": ultimo,
            "planejado": planejado, "prazo": _local(ate)}


# ───────────────────────── análises qualitativas ─────────────────────────

def rotulo_issue(issue: str) -> str:
    """'2026.2-MeasureSoftGram-DOC#42' -> 'DOC#42'."""
    return str(issue).split("-")[-1]


def _lista(x: pd.DataFrame) -> list[tuple[str, str | None]]:
    """[(rótulo, url)] das issues, para a tela mostrar cada uma como link."""
    return [(rotulo_issue(i), u if isinstance(u, str) and u else None)
            for i, u in zip(x["issue"], x["url"] if "url" in x else [None] * len(x))]


def analises(por_sprint: pd.DataFrame, linhas: pd.DataFrame) -> pd.DataFrame:
    """Fatos observados (números das linhas) e a interpretação possível de cada um."""
    out = []
    if por_sprint is None or por_sprint.empty:
        return pd.DataFrame(columns=["tema", "sprint", "fato", "interpretacao", "issues"])

    def add(tema, sprint, fato, interp, issues=None):
        out.append({"tema": tema, "sprint": sprint, "fato": fato, "interpretacao": interp, "issues": issues or []})

    concl = por_sprint[por_sprint["sprint_status"] == vel.STATUS_CONCLUIDA].reset_index(drop=True)
    for k, r in concl.iterrows():
        x = linhas[linhas["sprint"] == r["sprint"]]
        plan = r["sp_planejado"]
        if plan and not pd.isna(plan):
            dif = (r["sp_realizado"] - plan) / plan
            if abs(dif) >= LIMITE_DIFERENCA:
                nao = x[x["resultado"] == PLANEJADA_NAO_CONCLUIDA]
                add("Diferença planejado × realizado", r["sprint"],
                    f"planejado {plan:.0f} SP, realizado {r['sp_realizado']:.0f} SP ({dif * 100:+.0f}%); "
                    f"{len(nao)} story(ies) planejada(s) não concluída(s)",
                    "o time entregou bem menos do que se comprometeu" if dif < 0
                    else "entrou mais trabalho do que o planejado, ou o planejado estava subestimado",
                    _lista(nao) if len(nao) else [])
        anteriores = concl.iloc[:k]
        media_ant = anteriores["sp_realizado"].mean() if len(anteriores) else None
        if media_ant and plan and plan / media_ant >= LIMITE_OVERCOMMIT:
            add("Possível overcommitment", r["sprint"],
                f"planejado {plan:.0f} SP contra velocity média de {media_ant:.0f} SP nas sprints anteriores "
                f"({plan / media_ant:.1f}×)", "o compromisso ficou acima do histórico de entrega do time")
        elif plan and not len(anteriores):
            pass
        if k and concl.loc[k - 1, "sp_realizado"] is not None:
            ant = concl.loc[k - 1, "sp_realizado"]
            base = max(ant, 1)
            if abs(r["sp_realizado"] - ant) / base >= LIMITE_VARIACAO_VELOCITY:
                add("Variação de velocity", r["sprint"],
                    f"velocity foi de {ant:.0f} SP ({concl.loc[k - 1, 'sprint']}) para {r['sp_realizado']:.0f} SP",
                    "mudança grande de ritmo: conferir se houve mudança de escopo, de time ou de critério de "
                    "estimativa antes de tirar conclusão")
        if plan and r["sp_adicionado"] / plan >= LIMITE_ESCOPO:
            ad = x[x["adicionada"]]
            add("Mudança de escopo durante a sprint", r["sprint"],
                f"{int(r['stories_adicionadas'])} story(ies) ({r['sp_adicionado']:.0f} SP) entraram depois da "
                f"planning, {r['sp_adicionado'] / plan * 100:.0f}% do planejado; {int(r['stories_removidas'])} "
                "removida(s)", "o planejamento não se manteve estável durante a sprint", _lista(ad))
        feitas = x[x["concluida"] & (x["sp_realizado"].fillna(0) > 0)].sort_values("sp_realizado", ascending=False)
        if len(feitas) >= 5 and r["sp_realizado"]:
            topo = feitas.head(max(1, round(len(feitas) * 0.2)))
            parte = topo["sp_realizado"].sum() / r["sp_realizado"]
            if parte >= LIMITE_CONCENTRACAO:
                add("Concentração de pontos", r["sprint"],
                    f"{len(topo)} de {len(feitas)} stories concluídas somam {parte * 100:.0f}% do realizado",
                    "o resultado da sprint depende de poucas stories grandes: atraso numa delas pesa muito",
                    _lista(topo))
    levadas = linhas[linhas["levada_para"].notna()]
    for spr, x in levadas.groupby("sprint", sort=False):
        add("Stories levadas para a sprint seguinte", spr,
            f"{len(x)} story(ies) ({x['sp_atual'].map(_num).sum():.0f} SP) não concluída(s) e presentes na "
            f"{x['levada_para'].iloc[0]}", "trabalho iniciado e não terminado passa de sprint em sprint", _lista(x))
    nao = linhas[linhas["resultado"].isin([PLANEJADA_NAO_CONCLUIDA, ADICIONADA_NAO_CONCLUIDA])]
    rec = nao.groupby("issue_id").filter(lambda g: len(g) >= 2).drop_duplicates("issue_id")
    if len(rec):
        add("Não conclusão recorrente", "várias",
            f"{len(rec)} story(ies) ficaram sem concluir em 2 ou mais sprints",
            "itens grandes demais, bloqueados ou sem responsável: vale quebrar ou revisar", _lista(rec))
    sem_p = linhas[linhas["sem_estimativa_na_planning"]]
    for spr, x in sem_p.groupby("sprint", sort=False):
        add("Dado ausente", spr, f"{len(x)} story(ies) planejada(s) sem estimativa no momento da planning "
            "contam 0 SP no planejado", "o planejado desta sprint está subestimado", _lista(x))
    sem = linhas[linhas["sem_estimativa"]].drop_duplicates("issue_id")
    if len(sem):
        add("Dado ausente", "várias", f"{len(sem)} story(ies) seguem sem estimativa e contam 0 SP",
            "planejado e realizado ficam subestimados até alguém estimar", _lista(sem))
    return pd.DataFrame(out)


# ───────────────────────── sprint × sprint (#194, TASK38.05.01) ─────────────────────────

# (chave, rótulo, unidade, sentido): sentido +1 = maior é melhor, -1 = menor é melhor, 0 = só contexto
INDICADORES_COMPARACAO = [
    ("sp_planejado", "SP planejados", "SP", 0),
    ("sp_realizado", "SP entregues (velocity)", "SP", +1),
    ("taxa", "Entregue ÷ planejado", "%", +1),
    ("sp_realizado_fora_do_plano", "SP entregues fora do plano", "SP", 0),
    ("sp_adicionado", "SP adicionados depois da planning", "SP", -1),
    ("sp_removido", "SP removidos sem concluir", "SP", -1),
    ("stories_levadas", "Stories levadas para a sprint seguinte", "stories", -1),
    ("fluxo_concluidos", "Tasks e Bugs concluídos (throughput)", "itens", +1),
    ("bugs_concluidos", "Bugs concluídos", "itens", 0),
    ("lead_mediano", "Lead Time mediano de Tasks e Bugs", "dias", -1),
]


def _dia(t) -> pd.Timestamp | None:
    if t is None or pd.isna(t):
        return None
    t = pd.Timestamp(t)
    return (_local(t) if t.tzinfo is not None else t).normalize()


def _fluxo_na_sprint(itens: pd.DataFrame | None, ini, fim) -> dict:
    """Tasks/Bugs fechados entre o primeiro e o último dia da sprint (Brasília) e o Lead Time mediano deles."""
    vazio = {"fluxo_concluidos": float("nan"), "bugs_concluidos": float("nan"), "lead_mediano": float("nan")}
    a, b = _dia(ini), _dia(fim)
    if itens is None or a is None or b is None:
        return vazio
    if itens.empty:
        return {"fluxo_concluidos": 0, "bugs_concluidos": 0, "lead_mediano": float("nan")}
    f = itens[itens["fechada"].notna() & (itens["fechada"] >= a) & (itens["fechada"] < b + pd.Timedelta(days=1))]
    lead = f["lead_dias"].dropna()
    return {"fluxo_concluidos": len(f), "bugs_concluidos": int((f["tipo"] == "Bug").sum()),
            "lead_mediano": float(lead.median()) if not lead.empty else float("nan")}


def sprints_comparaveis(por_sprint: pd.DataFrame) -> list[str]:
    """Devolve, na ordem, só as sprints com sprint_status == velocity.STATUS_CONCLUIDA."""
    if por_sprint is None or por_sprint.empty or "sprint_status" not in por_sprint:
        return []
    c = por_sprint[por_sprint["sprint_status"] == vel.STATUS_CONCLUIDA]
    return list(c["sprint"]) if "sprint" in c else []


def comparar_sprints(por_sprint: pd.DataFrame, a: str, b: str, itens: pd.DataFrame | None = None) -> pd.DataFrame:
    """Sprint ``a`` × sprint ``b``: uma linha por indicador com os dois valores, a diferença (b − a) e a leitura.

    ``por_sprint`` é a saída de ``resumo_por_sprint`` (pontos só de US, como a velocity) e ``itens`` a de
    ``fluxo.itens_de_fluxo`` (Tasks e Bugs, sem pontos). ``leitura``: "melhorou", "piorou", "igual" ou "" (indicador
    de contexto, sem lado bom). Sprint fora do resumo = DataFrame vazio.
    """
    if por_sprint is None or por_sprint.empty:
        return pd.DataFrame()
    s = por_sprint.set_index("sprint")
    if a not in s.index or b not in s.index:
        return pd.DataFrame()
    va = {**s.loc[a].to_dict(), **_fluxo_na_sprint(itens, s.loc[a, "sprint_inicio"], s.loc[a, "sprint_fim"])}
    vb = {**s.loc[b].to_dict(), **_fluxo_na_sprint(itens, s.loc[b, "sprint_inicio"], s.loc[b, "sprint_fim"])}
    linhas = []
    for chave, rotulo, unidade, sentido in INDICADORES_COMPARACAO:
        x, y = va.get(chave), vb.get(chave)
        x = float("nan") if x is None or pd.isna(x) else float(x)
        y = float("nan") if y is None or pd.isna(y) else float(y)
        dif = y - x
        if sentido == 0 or pd.isna(dif):
            leitura = ""
        elif abs(dif) < 1e-9:
            leitura = "igual"
        else:
            leitura = "melhorou" if dif * sentido > 0 else "piorou"
        linhas.append({"chave": chave, "indicador": rotulo, "unidade": unidade, "a": x, "b": y, "diferenca": dif,
                       "leitura": leitura})
    return pd.DataFrame(linhas)


def analise_comparacao(tab: pd.DataFrame, a: str, b: str) -> str | None:
    """Leitura crítica da comparação: o que melhorou, o que piorou e a decisão que isso apoia."""
    from src.metrics.calculations import num
    if tab is None or tab.empty:
        return None
    t = tab.set_index("chave")

    singular = {"stories": "story", "itens": "item", "dias": "dia"}

    def fmt(chave, v):
        u = t.loc[chave, "unidade"]
        if u == "%":
            return f"{num(v)}%"
        return f"{num(v, 1 if u == 'dias' else 0)} {singular.get(u, u) if v == 1 else u}"

    melhor = [r for r in tab.itertuples() if r.leitura == "melhorou"]
    pior = [r for r in tab.itertuples() if r.leitura == "piorou"]
    partes = [f"Leitura crítica: da {a} para a {b}"]
    va, vb = t.loc["sp_realizado", "a"], t.loc["sp_realizado", "b"]
    if not (pd.isna(va) or pd.isna(vb)):
        partes.append(f", a entrega de US foi de {fmt('sp_realizado', va)} para {fmt('sp_realizado', vb)}")
        ta, tb = t.loc["taxa", "a"], t.loc["taxa", "b"]
        if not (pd.isna(ta) or pd.isna(tb)):
            partes.append(f" ({fmt('taxa', ta)} → {fmt('taxa', tb)} do planejado)")
    partes.append(".")
    if melhor:
        partes.append(" Melhorou: " + "; ".join(f"{r.indicador} ({fmt(r.chave, r.a)} → {fmt(r.chave, r.b)})"
                                              for r in melhor) + ".")
    if pior:
        partes.append(" Piorou: " + "; ".join(f"{r.indicador} ({fmt(r.chave, r.a)} → {fmt(r.chave, r.b)})"
                                            for r in pior) + ".")
    if not melhor and not pior:
        partes.append(" Nenhum indicador mudou de forma comparável.")
    chaves_pior = {r.chave for r in pior}
    if chaves_pior & {"sp_realizado", "taxa"}:
        partes.append(" Decisão que isso apoia: investigar o que travou o aceite das US nesta sprint (bloqueios, "
                      "revisão, validação do PO) antes de planejar a próxima com o mesmo volume.")
        if chaves_pior & {"sp_adicionado", "sp_removido", "stories_levadas"}:
            partes.append(" Houve também mais mudança de escopo: proteger o que foi planejado depois da planning.")
    elif chaves_pior & {"sp_adicionado", "sp_removido", "stories_levadas"}:
        partes.append(" Decisão que isso apoia: proteger o escopo depois da planning (menos entrada e saída de "
                      "stories no meio da sprint) e estimar só o que cabe.")
    elif chaves_pior & {"lead_mediano", "fluxo_concluidos"}:
        partes.append(" Decisão que isso apoia: olhar a fila de Tasks e Bugs (página Fluxo); o trabalho técnico "
                      "ficou mais lento.")
    elif melhor:
        partes.append(" Decisão que isso apoia: manter as práticas da última sprint na próxima planning.")
    return "".join(partes)
