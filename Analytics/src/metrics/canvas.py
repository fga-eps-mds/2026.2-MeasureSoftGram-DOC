"""Cálculo e montagem dos blocos do Canvas Analytics (R1 → R2 → R3 contra as metas da R3)."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

import config
from src import theme
from src.metrics import fluxo, qrapids
from src.metrics.calculations import num, vazio

JANELAS = ("R1", "R2", "R3")
EIXOS = ("Produto", "Projeto", "Processo", "Gestão")
COLUNAS = ["bloco", "eixo", "titulo_bloco", "indicador", "R1", "R2", "R3", "status", "leitura", "onde"]

# Blocos alimentados por resumo.indicadores, por prefixo do nome do indicador (str.startswith).
BLOCOS = [
    {"id": "tecnica",  "eixo": "Produto",  "titulo": "Qualidade técnica (Sonar)",
     "prefixos": [("Cobertura (média", "Cobertura de testes"), "Duplicação (pior", "Bugs abertos", "Quality Gate",
                  "Segurança (pior repositório, Sonar)"]},
    {"id": "evm",      "eixo": "Projeto",  "titulo": "Custo e prazo (EVM)",
     "prefixos": [("SPI da", "SPI (prazo)"), "CPI (custo)"]},
    {"id": "escopo",   "eixo": "Projeto",  "titulo": "Escopo",
     "prefixos": ["Escopo da release", "Progresso da", "Taxa de conclusão das sprints"]},
    {"id": "ci",       "eixo": "Processo", "titulo": "Integração contínua",
     "prefixos": ["Sucesso da CI"]},
    {"id": "riscos",   "eixo": "Gestão",   "titulo": "Riscos",
     "prefixos": [("Riscos elevados não encerrados", "Plano de riscos")]},
    {"id": "decisoes", "eixo": "Gestão",   "titulo": "Decisões gerenciais",
     "prefixos": ["Decisões baseadas em dados"]},
]


def janelas(hoje) -> dict[str, tuple[pd.Timestamp, pd.Timestamp]]:
    """Janelas R1, R2 e R3 (do dia seguinte à anterior até min(hoje, entrega)), omitindo as que não começaram."""
    h = pd.Timestamp(hoje)
    base = qrapids.janelas(SimpleNamespace(hoje=h))
    if "Atual" in base:
        base["R3"] = base.pop("Atual")
    res = {}
    for r in JANELAS:
        if r not in base:
            continue
        ini, fim = base[r]
        if h < ini:
            continue
        res[r] = (ini, min(h, fim))
    return res


def alerta_sintese(ind_r3: pd.DataFrame | None) -> tuple[str, str] | None:
    """Retorna alerta ('unavailable', ...) se R3 estiver vazio/None; senão None (segue fluxo normal)."""
    if ind_r3 is None or ind_r3.empty:
        return "unavailable", "Sem dados da R3 para sintetizar o semestre."
    return None


def _normalizar_valor(v) -> str | None:
    return None if vazio(v) else str(v)


def montar(por_janela: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Alinha os indicadores de ``resumo.indicadores`` nas janelas R1, R2 e R3 por bloco e prefixo."""
    por_janela = por_janela or {}
    linhas = []
    for bloco in BLOCOS:
        for prefixo in bloco["prefixos"]:
            achados = {}
            for r in JANELAS:
                df = por_janela.get(r)
                if df is None or df.empty or "indicador" not in df:
                    continue
                m = df[df["indicador"].fillna("").astype(str).str.startswith(prefixo)]
                if not m.empty:
                    achados[r] = m.iloc[0]
            if not achados:
                continue
            ult = achados["R3"] if "R3" in achados else achados[max(achados, key=JANELAS.index)]
            r3 = achados.get("R3")
            linhas.append({
                "bloco": bloco["id"],
                "eixo": bloco["eixo"],
                "titulo_bloco": bloco["titulo"],
                "indicador": str(ult["indicador"]),
                "R1": _normalizar_valor(achados["R1"].get("valor")) if "R1" in achados else None,
                "R2": _normalizar_valor(achados["R2"].get("valor")) if "R2" in achados else None,
                "R3": _normalizar_valor(r3.get("valor")) if r3 is not None else None,
                "status": str(r3.get("status", "unavailable")) if r3 is not None else "unavailable",
                "leitura": str(r3.get("leitura", "")) if r3 is not None else "sem dado na R3",
                "onde": str(r3.get("onde", ult.get("onde", ""))) if r3 is not None else str(ult.get("onde", "")),
            })
    return pd.DataFrame(linhas, columns=COLUNAS, dtype=object)


def _fmt_num(x, casas: int = 2) -> str | None:
    return None if vazio(x) else num(float(x), casas)


def linhas_qrapids(ind: pd.DataFrame | None) -> pd.DataFrame:
    """Converte ``qrapids.avaliar_releases(...)['indicadores']`` para o formato do Canvas."""
    if ind is None or ind.empty:
        return pd.DataFrame(columns=COLUNAS, dtype=object)
    from src.metrics import qrapids
    estados = {qrapids.STATUS["verde"]: "good", qrapids.STATUS["amarelo"]: "warning",
               qrapids.STATUS["vermelho"]: "critical", "Parcial": "neutral"}
    linhas = []
    for r in ind.itertuples():
        meta_str = _fmt_num(getattr(r, "meta", None), 2)
        linhas.append({
            "bloco": "qrapids",
            "eixo": "Produto",
            "titulo_bloco": "Qualidade (Q-Rapids)",
            "indicador": str(r.nome),
            "R1": _fmt_num(getattr(r, "R1", None), 2),
            "R2": _fmt_num(getattr(r, "R2", None), 2),
            "R3": _fmt_num(getattr(r, "Atual", None), 2),
            "status": estados.get(getattr(r, "situacao", None), "unavailable"),
            "leitura": f"meta ≥ {meta_str}" if meta_str is not None else "meta ≥ —",
            "onde": "Qualidade (Q-Rapids)",
        })
    return pd.DataFrame(linhas, columns=COLUNAS, dtype=object)


def linhas_fluxo(itens: pd.DataFrame | None, jan: dict, coletado: bool) -> pd.DataFrame:
    """Calcula itens concluídos, Lead Time e Cycle Time (mediana) em cada janela do Canvas."""
    if itens is None or itens.empty:
        return pd.DataFrame(columns=COLUNAS, dtype=object)
    fechadas, lt_med, ct_med = {}, {}, {}
    for r in JANELAS:
        if r not in jan:
            fechadas[r] = lt_med[r] = ct_med[r] = None
            continue
        ini, fim = jan[r]
        tc = fluxo.taxa_conclusao(itens, ini, fim)
        lt = fluxo.lead_time(itens, ini, fim)
        ct = fluxo.cycle_time(itens, ini, fim, coletado=coletado)
        f_val = tc.get("fechadas")
        fechadas[r] = None if vazio(f_val) else num(f_val, 0)
        l_val = lt.get("mediana")
        lt_med[r] = None if vazio(l_val) else num(l_val, 1)
        c_val = ct.get("mediana")
        ct_med[r] = None if vazio(c_val) else num(c_val, 1)

    base = {"bloco": "fluxo", "eixo": "Processo", "titulo_bloco": "Fluxo",
            "status": "neutral", "leitura": "informativo: sem meta no plano", "onde": "Fluxo"}
    linhas = [
        {**base, "indicador": "Itens concluídos",
         "R1": fechadas["R1"], "R2": fechadas["R2"], "R3": fechadas["R3"]},
        {**base, "indicador": "Lead time (mediana, dias)",
         "R1": lt_med["R1"], "R2": lt_med["R2"], "R3": lt_med["R3"]},
        {**base, "indicador": "Cycle time (mediana, dias)",
         "R1": ct_med["R1"], "R2": ct_med["R2"], "R3": ct_med["R3"]},
    ]
    return pd.DataFrame(linhas, columns=COLUNAS, dtype=object)


def linhas_uso_ia(evid: pd.DataFrame | None, jan: dict) -> pd.DataFrame:
    """Calcula usos registrados, aceitos e descartados em cada janela do Canvas."""
    if evid is None or evid.empty or "data" not in evid:
        return pd.DataFrame(columns=COLUNAS, dtype=object)

    jan = jan or {}
    d = pd.to_datetime(evid["data"])
    d_dia = d.dt.normalize()
    res_str = evid["resultado"].astype(str).str.lower().str.strip() if "resultado" in evid else pd.Series("", index=evid.index)

    registrados, aceitos, descartados = {}, {}, {}
    for r in JANELAS:
        if r not in jan:
            registrados[r] = aceitos[r] = descartados[r] = None
            continue
        ini, fim = jan[r]
        ini_dia = pd.Timestamp(ini).normalize()
        fim_dia = pd.Timestamp(fim).normalize()
        mask = (d_dia >= ini_dia) & (d_dia <= fim_dia)
        sub = evid[mask]

        registrados[r] = str(len(sub))
        if "resultado" in evid:
            sub_res = res_str[mask]
            aceitos[r] = str((sub_res == "aceito").sum())
            descartados[r] = str((sub_res == "descartado").sum())
        else:
            aceitos[r] = "0"
            descartados[r] = "0"

    base = {
        "bloco": "uso_ia",
        "eixo": "Gestão",
        "titulo_bloco": "Uso de IA",
        "status": "neutral",
        "leitura": "informativo: sem meta no plano",
        "onde": "Uso de IA",
    }
    linhas = [
        {**base, "indicador": "Usos registrados", "R1": registrados["R1"], "R2": registrados["R2"], "R3": registrados["R3"]},
        {**base, "indicador": "Aceitos", "R1": aceitos["R1"], "R2": aceitos["R2"], "R3": aceitos["R3"]},
        {**base, "indicador": "Descartados", "R1": descartados["R1"], "R2": descartados["R2"], "R3": descartados["R3"]},
    ]
    return pd.DataFrame(linhas, columns=COLUNAS, dtype=object)


def situacao_blocos(linhas: pd.DataFrame | None) -> dict[str, str]:
    """Mapeia cada bloco para o pior status entre os seus indicadores (via ``theme.pior``)."""
    if linhas is None or linhas.empty or "bloco" not in linhas:
        return {}
    return {bloco: theme.pior(list(grupo["status"]))
            for bloco, grupo in linhas.groupby("bloco", sort=False)}


# ───────────────────────── síntese do semestre ─────────────────────────

# Sentido de cada indicador do Canvas para dizer se melhorou ou piorou: (bloco, prefixo do indicador, sentido),
# +1 = maior é melhor, -1 = menor é melhor. Indicador fora da lista não entra na comparação: o escopo da release
# (crescer não é bom nem ruim por si) e o Uso de IA (contagem de registros, sem direção).
SENTIDO = [
    ("qrapids", "", +1),
    ("tecnica", "Cobertura", +1),
    ("tecnica", "Duplicação", -1),
    ("tecnica", "Bugs abertos", -1),
    ("tecnica", "Segurança", +1),
    ("evm", "SPI", +1),
    ("evm", "CPI", +1),
    ("escopo", "Progresso", +1),
    ("escopo", "Taxa de conclusão", +1),
    ("ci", "Sucesso da CI", +1),
    ("riscos", "Riscos elevados", -1),
    ("decisoes", "Decisões", +1),
    ("fluxo", "Itens concluídos", +1),
    ("fluxo", "Lead time", -1),
    ("fluxo", "Cycle time", -1),
]
NOTAS_SONAR = {"A": 5, "B": 4, "C": 3, "D": 2, "E": 1}   # nota de segurança: A é a melhor
_NUMERO = re.compile(r"-?\d+(?:\.\d{3})*(?:,\d+)?")

SINTESE = Path(__file__).resolve().parents[2] / "data" / "sintese.md"


def sentido(bloco: str, indicador: str) -> int:
    """+1 se maior é melhor, -1 se menor é melhor, 0 se o indicador não tem direção na síntese."""
    for b, prefixo, s in SENTIDO:
        if b == bloco and str(indicador).startswith(prefixo):
            return s
    return 0


def valor_comparavel(texto) -> float | None:
    """Número de um valor já formatado do Canvas ("86,5%", "0,78", "5 de 13", nota "A"); sem número = None."""
    if vazio(texto):
        return None
    t = str(texto).strip()
    if t in NOTAS_SONAR:
        return float(NOTAS_SONAR[t])
    m = _NUMERO.search(t)
    return float(m.group().replace(".", "").replace(",", ".")) if m else None


def comparar_semestre(linhas: pd.DataFrame | None) -> pd.DataFrame:
    """Primeira janela com dado (R1, ou R2 se a R1 não tiver) × R3 em cada indicador com direção.

    ``leitura``: "melhorou", "piorou" ou "igual". Indicador sem valor na R3 ou sem nenhuma janela anterior
    não entra: sem os dois pontos, não há evolução para ler.
    """
    colunas = ["bloco", "indicador", "inicio", "de", "para", "leitura"]
    if linhas is None or linhas.empty:
        return pd.DataFrame(columns=colunas)
    saida = []
    for r in linhas.itertuples():
        s = sentido(r.bloco, r.indicador)
        fim = valor_comparavel(r.R3)
        inicio = next((j for j in ("R1", "R2") if valor_comparavel(getattr(r, j)) is not None), None)
        if not s or fim is None or inicio is None:
            continue
        ini = valor_comparavel(getattr(r, inicio))
        leitura = "igual" if abs(fim - ini) < 1e-9 else ("melhorou" if (fim - ini) * s > 0 else "piorou")
        nome = re.sub(r" da Release \d+", "", str(r.indicador))   # o SPI da R1 não é o da "Release 03"
        saida.append({"bloco": r.bloco, "indicador": nome, "inicio": inicio, "de": str(getattr(r, inicio)),
                      "para": str(r.R3), "leitura": leitura})
    return pd.DataFrame(saida, columns=colunas)


def frases_sintese(comparacao: pd.DataFrame | None) -> dict[str, list[str]]:
    """Frases do que melhorou e do que piorou, montadas só com os valores da comparação."""
    out: dict[str, list[str]] = {"melhorou": [], "piorou": []}
    if comparacao is None or comparacao.empty:
        return out
    for r in comparacao.itertuples():
        if r.leitura in out:
            out[r.leitura].append(f"{r.indicador}: {r.de} na {r.inicio} → {r.para} na R3")
    return out


def texto_do_time(caminho: Path = SINTESE) -> str:
    """Leitura crítica escrita pelo time em ``data/sintese.md``; comentários HTML (as instruções) não contam."""
    try:
        texto = Path(caminho).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return ""
    return re.sub(r"<!--.*?-->", "", texto, flags=re.DOTALL).strip()
