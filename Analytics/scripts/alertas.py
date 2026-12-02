"""Registro das falhas e avisos de uma coleta, para o alerta do fim do workflow (scripts/alerta_falhas.py).

Os passos do workflow têm ``continue-on-error`` e cada script segue com os outros repositórios quando um
falha: sem este registro, a falha de um repositório deixava o passo verde e ninguém ficava sabendo.

* ``falha``: algo que deveria ter sido coletado e não foi (um repositório, uma release, um anexo). Abre a issue.
* ``aviso``: dado coletado com ressalva (teto da API, medida faltando). Só aparece no resumo da execução.

Com a variável ``ALERTAS_COLETA`` (caminho de um arquivo), cada registro vira uma linha JSON nesse arquivo.
No GitHub Actions também vira uma anotação (``::error::``/``::warning::``) na execução. Fora disso, não faz nada:
os scripts continuam imprimindo o próprio log.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

VARIAVEL = "ALERTAS_COLETA"
NIVEIS = ("falha", "aviso")


def _limpo(texto: str) -> str:
    return " ".join(str(texto).split())


def registrar(nivel: str, fonte: str, mensagem: str) -> None:
    if nivel not in NIVEIS:
        raise ValueError(f"nível inválido: {nivel}")
    fonte, mensagem = _limpo(fonte), _limpo(mensagem)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        comando = "error" if nivel == "falha" else "warning"
        print(f"::{comando} title={fonte}::{mensagem}", flush=True)
    caminho = os.environ.get(VARIAVEL)
    if caminho:
        with open(caminho, "a", encoding="utf-8") as f:
            f.write(json.dumps({"nivel": nivel, "fonte": fonte, "mensagem": mensagem}, ensure_ascii=False) + "\n")


def falha(fonte: str, mensagem: str) -> None:
    registrar("falha", fonte, mensagem)


def aviso(fonte: str, mensagem: str) -> None:
    registrar("aviso", fonte, mensagem)


def ler(caminho: Path | str | None) -> list[dict]:
    """Registros do arquivo, sem repetir (a mesma falha pode ser registrada mais de uma vez)."""
    if not caminho or not Path(caminho).exists():
        return []
    vistos, saida = set(), []
    for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(linha)
        except json.JSONDecodeError:
            continue
        chave = (item.get("nivel"), item.get("fonte"), item.get("mensagem"))
        if item.get("nivel") in NIVEIS and chave not in vistos:
            vistos.add(chave)
            saida.append(item)
    return saida
