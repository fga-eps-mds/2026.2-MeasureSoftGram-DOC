"""Verifica se a branch develop de cada repositório mudou desde a última coleta do SonarCloud.

Olha o último commit da develop (merge de PR ou push direto) e compara o SHA com o estado gravado.

Uso:
    python scripts/verificar_novos_prs.py                    # verifica todos os repositórios
    python scripts/verificar_novos_prs.py --repos Service   # verifica apenas o Service
    python scripts/verificar_novos_prs.py --force            # força resultado positivo (para workflow_dispatch)
    python scripts/verificar_novos_prs.py --dry-run          # simula sem gravar cursor em disco

Grava o estado em data/.last_pr_state.json (ou em --estado-saida, que o workflow só copia para lá
depois que o SonarCloud foi coletado) e emite variáveis para o $GITHUB_OUTPUT:
    houve_novo_pr=true|false
    repos_alvo=repo1,repo2,...
    resumo_prs=texto de resumo
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import config  # noqa: E402
from scripts import alertas  # noqa: E402
from src.zenhub.client import carregar_env  # noqa: E402

API = "https://api.github.com"
ARQUIVO_ESTADO = RAIZ / "data" / ".last_pr_state.json"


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

        # Busca exata
        if item_limpo in todos:
            if item_limpo not in selecionados:
                selecionados.append(item_limpo)
            continue

        # Busca com prefixo padrão do projeto
        com_prefixo = f"{config.PREFIXO_REPOS_PROJETO}{item_limpo}"
        if com_prefixo in todos:
            if com_prefixo not in selecionados:
                selecionados.append(com_prefixo)
            continue

        # Busca insensível a maiúsculas/minúsculas
        match = next((r for r in todos if r.lower() in (item_limpo.lower(), com_prefixo.lower())), None)
        if match and match not in selecionados:
            selecionados.append(match)

    return selecionados if selecionados else list(config.GITHUB_REPOS)


def carregar_estado(caminho: Path = ARQUIVO_ESTADO) -> dict:
    if caminho.exists():
        try:
            return json.loads(caminho.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def salvar_estado(estado: dict, caminho: Path = ARQUIVO_ESTADO) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8")


def consultar_ultimo_commit(sessao, org: str, repo: str, branch: str = "develop") -> dict | None:
    """Último commit da branch (o que o SonarCloud analisa). ``None`` se o repositório ou a branch não existem."""
    r = sessao.get(f"{API}/repos/{org}/{repo}/commits", params={"sha": branch, "per_page": 1}, timeout=30)
    if r.status_code in (404, 409, 422):      # sem repositório, repositório vazio ou sem a branch
        return None
    r.raise_for_status()
    dados = r.json() or []
    if not dados:
        return None
    c = dados[0]
    info = c.get("commit") or {}
    return {
        "sha": c.get("sha"),
        "date": (info.get("committer") or {}).get("date") or (info.get("author") or {}).get("date"),
        "title": (info.get("message") or "").splitlines()[0][:200] if info.get("message") else "",
        "author": (c.get("author") or {}).get("login") or (info.get("author") or {}).get("name") or "",
    }


def mudou(cursor: dict | None, commit: dict) -> bool:
    """A develop mudou desde o cursor?

    Compara o SHA do último commit. Cursor antigo, do tempo em que se olhava o último PR (sem ``sha``):
    mudou se o commit é posterior ao ``last_merged_at`` (o commit de merge tem a data do merge).
    """
    if not cursor:
        return True
    if cursor.get("sha"):
        return cursor["sha"] != commit["sha"]
    anterior = cursor.get("last_merged_at")
    return not anterior or (commit.get("date") or "") > anterior


def verificar(
    repos: list[str] | None = None,
    force: bool = False,
    init: bool = False,
    dry_run: bool = False,
    log=print,
    caminho_estado: Path = ARQUIVO_ESTADO,
    estado_saida: Path | None = None,
) -> dict:
    """Verifica se a branch develop de cada repositório mudou desde a última coleta do SonarCloud.

    Olha o último commit da develop (e não o último PR): pega merge de PR e push direto, e não se engana
    com PR antigo que voltou ao topo da lista por ter recebido um comentário.

    O novo estado vai para ``estado_saida`` (padrão: o próprio ``caminho_estado``). No workflow ele é gravado
    à parte e só substitui o estado depois que o SonarCloud foi coletado: se a coleta falhar, a mudança
    continua pendente e é coletada na próxima execução.

    Retorna um dicionário com:
        houve_novo_pr: bool (nome mantido: é o que o workflow lê)
        repos_alvo: list[str]
        novos_prs: dict[str, list[dict]] (commit mais recente de cada repositório que mudou)
        resumo: str
    """
    import requests

    carregar_env(RAIZ / ".env")
    token = os.environ.get("GITHUB_TOKEN")

    sessao = requests.Session()
    sessao.headers.update({
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    if token:
        sessao.headers["Authorization"] = f"Bearer {token}"

    repos_alvo = normalizar_repositorios(repos)
    log(f"Repositórios avaliados ({len(repos_alvo)}): {', '.join(repos_alvo)}")

    estado_anterior = carregar_estado(caminho_estado)
    novo_estado = dict(estado_anterior)

    branch_alvo = getattr(config, "SONAR_BRANCH", "develop")
    novos_encontrados: dict[str, list[dict]] = {}
    mensagens_resumo: list[str] = []

    for repo in repos_alvo:
        try:
            commit = consultar_ultimo_commit(sessao, config.GITHUB_ORG, repo, branch=branch_alvo)
        except Exception as erro:  # noqa: BLE001
            log(f"[{repo}] Aviso: falha ao consultar a {branch_alvo} ({erro.__class__.__name__}: {erro})")
            alertas.falha(f"Develop {repo}", f"não deu para ver se a {branch_alvo} mudou ({erro.__class__.__name__})")
            continue
        if not commit or not commit.get("sha"):
            continue

        registro = {"sha": commit["sha"], "date": commit["date"], "title": commit["title"],
                    "author": commit["author"]}
        if init:
            novo_estado[repo] = registro
            continue
        if mudou(estado_anterior.get(repo), commit):
            curto = commit["sha"][:7]
            log(f"[{repo}] {branch_alvo} mudou: {curto} - '{commit['title']}' por @{commit['author']} ({commit['date']})")
            novo_estado[repo] = registro
            novos_encontrados[repo] = [registro]
            mensagens_resumo.append(f"{repo}: {curto} ('{commit['title']}') por @{commit['author']}")
        else:
            log(f"[{repo}] Sem mudança na {branch_alvo} (último: {commit['sha'][:7]} em {commit['date']})")

    houve_novo_pr = bool(novos_encontrados) or force

    if force:
        log("Forçar coleta ativo: execução do SonarCloud autorizada.")
        resumo = f"Coleta forçada manualmente para: {', '.join(repos_alvo)}"
    elif novos_encontrados:
        resumo = "; ".join(mensagens_resumo)
    else:
        resumo = f"Nenhuma mudança na branch {branch_alvo} nos repositórios avaliados."

    if not dry_run and (novos_encontrados or init):
        destino = estado_saida or caminho_estado
        salvar_estado(novo_estado, destino)
        log(f"Estado salvo em {destino}")

    resultado = {
        "houve_novo_pr": houve_novo_pr,
        "repos_alvo": repos_alvo,
        "novos_prs": novos_encontrados,
        "resumo": resumo,
    }

    # Integração com GitHub Actions Step Outputs
    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output and Path(github_output).exists():
        with open(github_output, "a", encoding="utf-8") as f:
            f.write(f"houve_novo_pr={'true' if houve_novo_pr else 'false'}\n")
            f.write(f"repos_alvo={','.join(repos_alvo)}\n")
            f.write(f"resumo_prs={' '.join(resumo.splitlines())}\n")

    return resultado


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica se a branch develop mudou desde a última coleta do SonarCloud.")
    parser.add_argument("--repos", type=str, default="", help="Lista de repositórios (ou 'todos')")
    parser.add_argument("--force", action="store_true", help="Força resultado positivo")
    parser.add_argument("--init", action="store_true", help="Apenas inicializa o cursor sem disparar coleta")
    parser.add_argument("--dry-run", action="store_true", help="Executa sem salvar o arquivo de estado")
    parser.add_argument("--estado-saida", type=Path, default=None,
                        help="Grava o novo estado neste arquivo em vez de data/.last_pr_state.json")
    args = parser.parse_args()

    res = verificar(repos=args.repos, force=args.force, init=args.init, dry_run=args.dry_run,
                    estado_saida=args.estado_saida)
    print(f"\nResultado: houve_novo_pr={res['houve_novo_pr']}")
    print(f"Resumo: {res['resumo']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
