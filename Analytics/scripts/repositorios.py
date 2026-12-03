"""Nomes dos repositórios aceitos pelos scripts de coleta."""

from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import config  # noqa: E402


def normalizar_repositorios(entrada: str | list[str] | None) -> list[str]:
    """Converte entrada do usuário (nomes curtos ou completos) para a lista de repositórios do config.GITHUB_REPOS."""
    if not entrada:
        return list(config.GITHUB_REPOS)

    if isinstance(entrada, str):
        if entrada.strip().lower() in ("todos", "all", "*", ""):
            return list(config.GITHUB_REPOS)
        partes = [p.strip() for p in entrada.replace(";", ",").split(",") if p.strip()]
    else:
        partes = [str(p).strip() for p in entrada if str(p).strip()]

    todos = config.GITHUB_REPOS
    selecionados: list[str] = []

    for item in partes:
        item_limpo = item
        if item_limpo.startswith(config.GITHUB_ORG + "_"):
            item_limpo = item_limpo[len(config.GITHUB_ORG) + 1:]
        if item_limpo.startswith(config.GITHUB_ORG + "/"):
            item_limpo = item_limpo[len(config.GITHUB_ORG) + 1:]

        if item_limpo in todos:
            if item_limpo not in selecionados:
                selecionados.append(item_limpo)
            continue

        com_prefixo = f"{config.PREFIXO_REPOS_PROJETO}{item_limpo}"
        if com_prefixo in todos:
            if com_prefixo not in selecionados:
                selecionados.append(com_prefixo)
            continue

        match = next((r for r in todos if r.lower() in (item_limpo.lower(), com_prefixo.lower())), None)
        if match and match not in selecionados:
            selecionados.append(match)

    return selecionados if selecionados else list(config.GITHUB_REPOS)
