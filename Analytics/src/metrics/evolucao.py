"""Evolução no semestre: velocidade, cobertura e defeitos em R1, R2 e R3 (TASK38.01.03).

Funções puras (sem Streamlit), para a Visão Executiva e o Canvas Analytics usarem o mesmo cálculo.
As janelas são as de :func:`qrapids.janelas`: R1 e R2 fechadas e a R3 do dia seguinte à entrega da R2
até hoje (ou até a entrega da R3, o que vier antes). Toda frase da análise sai dos números.

* **Velocidade** — story points concluídos por sprint (``velocity`` de ``calculate_velocity``, a mesma
  da página Gestão ágil). A sprint entra na release em que termina (data local); a média usa só as
  sprints concluídas.
* **Cobertura** — ``coverage`` do SonarCloud na branch do plano, média dos repositórios com coleta,
  no último dia com dado até o fim da janela (``sonar.serie_agregada``).
* **Defeitos** — issues de bug do GitHub (tipo Bug, rótulo ``bug`` ou título começando com ``[BUG``),
  sem PRs. Contam as registradas na janela, as corrigidas na janela e as que estavam abertas no fim dela.
* **Bugs do SonarCloud** — ``bugs`` da análise estática, soma dos repositórios no fim da janela.
"""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

import config
from src.data import sonar
from src.metrics.calculations import num, vazio

RELEASES = ("R1", "R2", "R3")
FUSO = "America/Sao_Paulo"
COLUNAS = ["dimensao", "indicador", "unidade", "R1", "R2", "R3", "fonte", "definicao"]
CONCLUIDA = "concluída"
ANDAMENTO = "em andamento"

# indicadores que vão para o gráfico (um por dimensão)
PRINCIPAIS = ("Velocidade média", "Cobertura de testes", "Defeitos registrados")


def janelas(hoje, fim_atual=None) -> dict[str, tuple[pd.Timestamp, pd.Timestamp]]:
    """R1, R2 e R3, com as mesmas datas da avaliação do plano de qualidade (``qrapids.janelas``)."""
    from src.metrics import qrapids
    h = pd.Timestamp(hoje)
    if h.tz is not None:
        h = h.tz_localize(None)
    j = qrapids.janelas(SimpleNamespace(hoje=h), fim_atual)
    base = {"R1": j["R1"], "R2": j["R2"], "R3": j["Atual"]}
    out = {}
    for r, (ini, fim) in base.items():
        if ini > h:
            continue
        novo_fim = fim if (r == "R3" and fim_atual is not None) else min(fim, h)
        out[r] = (ini, novo_fim)
    return out


def _local(ts) -> pd.Series:
    """Datas em UTC (ou sem fuso) para o horário de Brasília, sem fuso."""
    s = pd.to_datetime(pd.Series(ts), errors="coerce", utc=True)
    return s.dt.tz_convert(FUSO).dt.tz_localize(None)


def _release_da_data(dia, jan: dict) -> str | None:
    if vazio(dia):
        return None
    d = pd.Timestamp(dia).normalize()
    return next((r for r, (ini, fim) in jan.items() if ini <= d <= fim), None)


# ───────────────────────── velocidade ─────────────────────────

def velocidade(sprints: pd.DataFrame | None, jan: dict) -> dict[str, dict]:
    """Por release: sprints, média de SP por sprint concluída e total de SP concluídos.

    ``sprints`` é a saída de ``velocity.calculate_velocity`` (colunas ``sprint_label``, ``end_date``,
    ``status`` e ``velocity``). Sprint futura não entra; a em andamento soma no total, mas não na média.
    """
    vaz = {"media": None, "total": None, "concluidas": 0, "em_andamento": 0, "sprints": [], "maior": None}
    out = {r: dict(vaz) for r in jan}
    if sprints is None or sprints.empty:
        return out
    s = sprints.copy()
    s["_fim"] = _local(s["end_date"]).values
    s["_rel"] = [_release_da_data(d, jan) for d in s["_fim"]]
    s = s[s["_rel"].notna() & s["status"].isin([CONCLUIDA, ANDAMENTO])]
    for r, g in s.groupby("_rel", sort=False):
        v = pd.to_numeric(g["velocity"], errors="coerce").fillna(0.0)
        conc = g["status"] == CONCLUIDA
        total = float(v.sum())
        maior = None
        if total > 0:
            i = v.idxmax()
            maior = {"sprint": str(g.loc[i, "sprint_label"]), "sp": float(v.loc[i]), "parcela": float(v.loc[i]) / total}
        out[r] = {"media": float(v[conc].mean()) if conc.any() else None, "total": total,
                  "concluidas": int(conc.sum()), "em_andamento": int((~conc).sum()),
                  "sprints": [str(x) for x in g["sprint_label"]], "maior": maior}
    return out


# ───────────────────────── SonarCloud ─────────────────────────

def no_fim(serie: pd.DataFrame | None, metrica: str, jan: dict, repos: list[str] | None = None,
           branch: str | None = None) -> dict[str, dict]:
    """Valor agregado de ``metrica`` no último dia com coleta até o fim de cada janela."""
    out = {r: {"valor": None, "dia": None, "repos": 0} for r in jan}
    if serie is None or serie.empty:
        return out
    s = serie
    if branch and "branch" in s:
        s = s[s["branch"] == branch]
    ag = sonar.serie_agregada(s, metrica, repos)
    if ag.empty:
        return out
    dia = pd.to_datetime(ag["dia"])
    ag = ag.assign(dia=dia.dt.tz_localize(None) if dia.dt.tz is not None else dia)
    for r, (_ini, fim) in jan.items():
        ate = ag[ag["dia"] <= pd.Timestamp(fim)]
        if not ate.empty:
            u = ate.iloc[-1]
            out[r] = {"valor": float(u["valor"]), "dia": pd.Timestamp(u["dia"]), "repos": int(u["repos"])}
    return out


# ───────────────────────── defeitos ─────────────────────────

def issues_de_bug(issues: pd.DataFrame | None) -> pd.DataFrame:
    """Issues (sem PRs) de bug: tipo Bug, rótulo ``bug`` ou título começando com ``[BUG``."""
    if issues is None or issues.empty:
        return pd.DataFrame(columns=["repositorio", "number", "title", "created_at", "closed_at"])
    g = issues
    if "is_pull_request" in g:
        g = g[~g["is_pull_request"].fillna(False).astype(bool)]
    rotulo = g["labels"].apply(lambda ls: any(str(x).strip().lower() == "bug" for x in (ls if isinstance(ls, list) else [])))\
        if "labels" in g else pd.Series(False, index=g.index)
    tipo = g["type"].fillna("").astype(str).str.strip().str.lower().eq("bug") if "type" in g \
        else pd.Series(False, index=g.index)
    titulo = g["title"].fillna("").astype(str).str.strip().str.upper().str.startswith("[BUG") if "title" in g \
        else pd.Series(False, index=g.index)
    return g[rotulo | tipo | titulo]


def defeitos(issues: pd.DataFrame | None, jan: dict) -> dict[str, dict]:
    """Por janela: registrados, corrigidos e em aberto no fim (datas no horário de Brasília)."""
    if issues is None or issues.empty:
        return {r: {"registrados": None, "corrigidos": None, "abertos_no_fim": None} for r in jan}
    out = {r: {"registrados": 0, "corrigidos": 0, "abertos_no_fim": 0} for r in jan}
    b = issues_de_bug(issues)
    if b.empty:
        return out
    criada = _local(b["created_at"]).reset_index(drop=True)
    fechada = _local(b["closed_at"]).reset_index(drop=True)
    for r, (ini, fim) in jan.items():
        ini, ate = pd.Timestamp(ini), pd.Timestamp(fim) + pd.Timedelta(days=1)   # fim inclusivo
        out[r] = {"registrados": int(((criada >= ini) & (criada < ate)).sum()),
                  "corrigidos": int(((fechada >= ini) & (fechada < ate)).sum()),
                  "abertos_no_fim": int(((criada < ate) & (fechada.isna() | (fechada >= ate))).sum())}
    return out


# ───────────────────────── montagem e análise ─────────────────────────

def montar(vel: dict, cob: dict, dfs: dict, bugs_sonar: dict) -> pd.DataFrame:
    """Uma linha por indicador, com R1, R2 e R3 numéricos (None quando falta dado)."""
    def linha(dim, ind, unid, valores, fonte, definicao):
        return {"dimensao": dim, "indicador": ind, "unidade": unid,
                **{r: valores.get(r) for r in RELEASES}, "fonte": fonte, "definicao": definicao}

    def col(d, chave):
        return {r: (d.get(r) or {}).get(chave) for r in RELEASES}

    linhas = [
        linha("Velocidade", "Velocidade média", "SP por sprint", col(vel, "media"), "ZENHUB",
              "média dos story points concluídos nas sprints concluídas da release"),
        linha("Velocidade", "Story points concluídos", "SP", col(vel, "total"), "ZENHUB",
              "soma dos story points concluídos nas sprints da release (inclui a sprint em andamento)"),
        linha("Cobertura", "Cobertura de testes", "%", col(cob, "valor"), "SONAR",
              "coverage do SonarCloud, média dos repositórios com coleta no último dia até o fim da release"),
        linha("Defeitos", "Defeitos registrados", "issues", col(dfs, "registrados"), "GITHUB",
              "issues de bug abertas na janela da release (tipo Bug, rótulo bug ou título [BUG)"),
        linha("Defeitos", "Defeitos corrigidos", "issues", col(dfs, "corrigidos"), "GITHUB",
              "issues de bug fechadas na janela da release"),
        linha("Defeitos", "Defeitos em aberto no fim", "issues", col(dfs, "abertos_no_fim"), "GITHUB",
              "issues de bug registradas até o fim da release e ainda abertas nessa data"),
        linha("Defeitos", "Bugs do SonarCloud", "bugs", col(bugs_sonar, "valor"), "SONAR",
              "bugs da análise estática, soma dos repositórios no último dia até o fim da release"),
    ]
    return pd.DataFrame(linhas, columns=COLUNAS)


def _fmt(v, unidade: str) -> str:
    if vazio(v):
        return "—"
    if unidade == "%":
        return num(float(v), 1) + "%"
    return num(float(v), 1 if unidade == "SP por sprint" else 0)


def _serie(df: pd.DataFrame, indicador: str) -> tuple[dict, str] | None:
    m = df[df["indicador"] == indicador]
    if m.empty:
        return None
    r = m.iloc[0]
    return {k: r[k] for k in RELEASES}, r["unidade"]


def _trajeto(valores: dict, unidade: str) -> str:
    return " → ".join(f"{_fmt(valores[r], unidade)} ({r})" for r in RELEASES)


def analise(df: pd.DataFrame, vel: dict | None = None, jan: dict | None = None,
            prazo_r3=None) -> list[str]:
    """Frases curtas sobre a evolução, todas calculadas a partir de ``df`` (e do detalhe da velocidade)."""
    frases = []
    s = _serie(df, "Velocidade média")
    if s and any(not vazio(v) for v in s[0].values()):
        v, u = s
        f = f"Velocidade média: {_trajeto(v, u)} SP por sprint concluída."
        sem = [r for r in RELEASES if not vazio(v[r]) and v[r] == 0]
        if sem:
            f += f" {', '.join(sem)} sem story points concluídos."
        frases.append(f)
        if vel:
            conc = [(r, vel[r]["maior"]) for r in RELEASES if (vel.get(r) or {}).get("maior")
                    and vel[r]["maior"]["parcela"] >= 0.5 and len(vel[r]["sprints"]) > 1]
            for r, m in conc:
                frases.append(f"Na {r}, {num(m['parcela'] * 100, 0)}% dos SP concluídos vieram de uma sprint "
                              f"({m['sprint']}, {num(m['sp'], 0)} SP): a entrega se concentrou, não foi contínua.")
    s = _serie(df, "Cobertura de testes")
    if s:
        v, u = s
        presentes = [r for r in RELEASES if not vazio(v[r])]
        if len(presentes) >= 2:
            dif = float(v[presentes[-1]]) - float(v[presentes[0]])
            sentido = "subiu" if dif > 0.05 else ("caiu" if dif < -0.05 else "ficou estável")
            frases.append(f"Cobertura de testes: {_trajeto(v, u)}; {sentido} "
                          f"{num(abs(dif), 1)} p.p. entre {presentes[0]} e {presentes[-1]}.")
        elif presentes:
            frases.append(f"Cobertura de testes: {_trajeto(v, u)}.")
    reg, abe, cor = (_serie(df, x) for x in ("Defeitos registrados", "Defeitos em aberto no fim", "Defeitos corrigidos"))
    if reg and abe and cor and any(not vazio(v) for s in (reg, abe, cor) for v in s[0].values()):
        frases.append(f"Defeitos registrados no GitHub: {_trajeto(reg[0], 'issues')}; corrigidos: "
                      f"{_trajeto(cor[0], 'issues')}. Em aberto no fim de cada janela: {_trajeto(abe[0], 'issues')}.")
    s = _serie(df, "Bugs do SonarCloud")
    if s and any(not vazio(x) for x in s[0].values()):
        frases.append(f"Bugs da análise estática (SonarCloud): {_trajeto(*s)}.")
    if jan and "R3" in jan and prazo_r3 is not None and pd.Timestamp(jan["R3"][1]) < pd.Timestamp(prazo_r3):
        frases.append(f"A R3 ainda não fechou: os números dela vão até {jan['R3'][1]:%d/%m/%Y}.")
    return frases


def calcular(ctx, f: dict | None = None, fim_atual=None) -> dict:
    """Junta as fontes do contexto do painel e devolve ``{"tabela", "analise", "janelas", "detalhe"}``."""
    f = f or {}
    jan = janelas(ctx.hoje, fim_atual)
    repos = [r for r in config.QRAPIDS["linguagem"] if not f.get("repos")
             or sonar.nome_curto(r) in f["repos"] or r in f["repos"]]
    branch = f.get("branch") or config.SONAR_BRANCH
    vel = velocidade(getattr(ctx, "zh_sprints", None), jan)
    serie = getattr(ctx, "sonar_serie", None)
    cob = no_fim(serie, "coverage", jan, repos, branch)
    bs = no_fim(serie, "bugs", jan, repos, branch)
    dfs = defeitos(getattr(ctx, "gh_issues_coleta", None), jan)
    tab = montar(vel, cob, dfs, bs)
    return {"tabela": tab, "analise": analise(tab, vel, jan, config.RELEASES["R3"]), "janelas": jan,
            "detalhe": {"velocidade": vel, "cobertura": cob, "defeitos": dfs, "bugs_sonar": bs, "repos": repos,
                        "branch": branch}}
