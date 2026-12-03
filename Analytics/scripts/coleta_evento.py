"""Coleta o JSON do SonarCloud do commit da develop avisado por um repositório (coleta-evento.yml)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import config  # noqa: E402
from scripts import alertas  # noqa: E402
from scripts.coleta_releases import (API, PASTA_DADOS, _sessao, analise_sonar, arvore_msgram,  # noqa: E402
                                     confere, faltam_no_msgram, nome_arquivo, projeto_sonar)
from src.data import sonar_api  # noqa: E402
from src.data.sonar import PASTA_API  # noqa: E402
from src.zenhub.client import carregar_env  # noqa: E402

PASTA_EVENTOS = PASTA_API / "eventos"
BRANCH = "develop"
_SHA = re.compile(r"^[0-9a-f]{40}$")


class AvisoInvalido(ValueError):
    pass


def validar_aviso(repositorio: str, sha: str) -> tuple[str, str]:
    repo = (repositorio or "").strip()
    if repo.startswith(config.GITHUB_ORG + "/"):
        repo = repo[len(config.GITHUB_ORG) + 1:]
    if not projeto_sonar(repo):
        raise AvisoInvalido(f"repositório sem projeto no SonarCloud: {repositorio!r}")
    sha = (sha or "").strip().lower()
    if not _SHA.match(sha):
        raise AvisoInvalido(f"SHA inválido: {sha!r}")
    return repo, sha


def caminho_registro(pasta: Path, repo: str, sha: str) -> Path:
    return pasta / repo / f"{sha}.json"


def pr_do_commit(sessao, repo: str, sha: str) -> int | None:
    try:
        r = sessao.get(f"{API}/repos/{config.GITHUB_ORG}/{repo}/commits/{sha}/pulls", timeout=30)
        if r.status_code != 200:
            return None
        prs = [p for p in (r.json() or []) if isinstance(p, dict)]
    except Exception:  # noqa: BLE001
        return None
    escolhidos = [p for p in prs if p.get("merged_at")] or prs
    return escolhidos[0].get("number") if escolhidos else None


def executar(repositorio: str, sha: str, *, pasta_dados: Path = PASTA_DADOS, pasta_eventos: Path = PASTA_EVENTOS,
             cliente=None, sessao=None, agora: datetime | None = None, log=print) -> Path | None:
    repo, sha = validar_aviso(repositorio, sha)
    registro = caminho_registro(pasta_eventos, repo, sha)
    if registro.exists():
        log(f"{repo} {sha[:7]}: já coletado")
        return None

    if cliente is None or sessao is None:
        carregar_env(RAIZ / ".env")
    cliente = cliente or sonar_api.SonarClient.do_ambiente(url=config.SONAR_URL, organizacao=config.SONAR_ORGANIZACAO)
    sessao = sessao or _sessao(os.environ.get("GITHUB_TOKEN"))
    momento = agora or datetime.now(timezone.utc)
    projeto = projeto_sonar(repo)

    analise = analise_sonar(cliente, projeto)
    bate = confere(sha, analise.get("revisao"))
    item = {"repositorio": repo, "sha": sha, "pr": pr_do_commit(sessao, repo, sha),
            "coletado_em": momento.astimezone(timezone.utc).isoformat(timespec="seconds"),
            "revisao_sonar": analise.get("revisao"), "analise_sonar_em": analise.get("data"), "confere": bate}

    destino = None
    if bate is False:
        item["situacao"] = "substituido"
        log(f"{repo} {sha[:7]}: o SonarCloud já analisou {analise['revisao'][:7]}")
        alertas.aviso(f"Evento {repo}", f"{sha[:7]}: a develop andou antes da coleta (análise atual "
                      f"{analise['revisao'][:7]}); o aviso do commit novo coleta o estado atual")
    else:
        arvore = arvore_msgram(cliente, projeto)
        faltam = faltam_no_msgram(arvore)
        if faltam:
            alertas.aviso(f"Evento {repo}", f"{sha[:7]}: sem {', '.join(faltam)} no SonarCloud; o msgram vai recusar o JSON")
        if bate is None:
            alertas.aviso(f"Evento {repo}", f"{sha[:7]}: não deu para conferir a revisão da análise no SonarCloud")
        pasta_dados.mkdir(parents=True, exist_ok=True)
        destino = pasta_dados / nome_arquivo(repo, BRANCH, momento)
        destino.write_text(json.dumps(arvore), encoding="utf-8")
        item.update(situacao="coletado", arquivo=destino.name, componentes=len(arvore["components"]),
                    faltam_no_msgram=faltam)
        log(f"{repo} {sha[:7]}: {destino.name} gravado (PR {item['pr']})")

    registro.parent.mkdir(parents=True, exist_ok=True)
    registro.write_text(json.dumps(item, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return destino


def main() -> int:
    parser = argparse.ArgumentParser(description="Coleta o JSON do SonarCloud do commit da develop avisado.")
    parser.add_argument("--repositorio", required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args()
    try:
        executar(args.repositorio, args.sha)
    except AvisoInvalido as erro:
        alertas.falha("Evento", f"aviso recusado: {erro}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
