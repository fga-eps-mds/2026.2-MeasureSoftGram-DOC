"""Coleta as métricas de qualidade pela API do SonarCloud.

Uso (na pasta Analytics/):

    python scripts/coleta_sonar.py                          # coleta todos os projetos
    python scripts/coleta_sonar.py --repos Service          # coleta apenas o Service
    python scripts/coleta_sonar.py --repos "Service, Front"  # coleta apenas os indicados
    python scripts/coleta_sonar.py --pendentes              # só os projetos com análise nova no SonarCloud

Grava ``data/sonar/sonar-AAAA-MM-DDTHHMM.json`` com as métricas atuais, por componente,
histórico, Quality Gate e issues abertas. Se rodado para um subconjunto de repositórios,
mescla com o snapshot anterior para não perder os dados dos demais.

Com ``--pendentes``, compara a última análise de cada projeto no SonarCloud com a registrada em
``data/sonar/analises.json`` e coleta só os que mudaram (``--forcar`` coleta todos os pedidos).

O token nunca é impresso.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import config  # noqa: E402
from scripts import alertas  # noqa: E402
from scripts.saneamento_dados import mesmo_payload  # noqa: E402
from scripts.coleta_releases import analise_sonar  # noqa: E402
from scripts.repositorios import normalizar_repositorios  # noqa: E402
from src.data import sonar_api  # noqa: E402
from src.data.sonar import PASTA_API, ultimo_snapshot  # noqa: E402
from src.zenhub.client import carregar_env  # noqa: E402


def filtrar_projetos_sonar(repos: list[str] | str | None) -> list[str]:
    """Filtra config.SONAR_PROJETOS com base nos repositórios desejados."""
    if not repos:
        return list(config.SONAR_PROJETOS)

    repos_norm = normalizar_repositorios(repos)
    filtrados = []
    for proj in config.SONAR_PROJETOS:
        nome_repo = proj.split("_", 1)[1] if "_" in proj else proj
        if nome_repo in repos_norm:
            filtrados.append(proj)
    return filtrados if filtrados else list(config.SONAR_PROJETOS)


class ColetaIncompleta(sonar_api.SonarError):
    """Algum projeto pedido falhou. O snapshot foi gravado com o ``erro`` nele, mas a coleta não conta como feita:
    o workflow não avança o estado da develop e tenta de novo na próxima execução."""

    def __init__(self, destino: Path, repos: list[str]):
        super().__init__(f"projetos com erro: {', '.join(repos)} (snapshot em {destino.name})")
        self.destino, self.repos = destino, repos


def projetos_com_erro(snap: dict, projetos_alvo: list[str]) -> list[str]:
    alvo = set(projetos_alvo)
    return [p.get("repositorio") or p.get("key") for p in snap.get("projetos", [])
            if p.get("key") in alvo and p.get("erro")]


def _cliente():
    carregar_env(RAIZ / ".env")
    return sonar_api.SonarClient.do_ambiente(url=config.SONAR_URL, organizacao=config.SONAR_ORGANIZACAO)


def executar(pasta: Path = PASTA_API, repos: list[str] | str | None = None, log=print, cliente=None) -> Path:
    cliente = cliente or _cliente()

    projetos_alvo = filtrar_projetos_sonar(repos)
    log(f"Projetos SonarCloud a coletar ({len(projetos_alvo)}): {', '.join(projetos_alvo)}")

    snap = sonar_api.coletar(cliente, projetos_alvo, config.SONAR_BRANCH, config.SONAR_BUSCA, log=log)
    falhas = projetos_com_erro(snap, projetos_alvo)

    snap_antigo, nome_antigo = ultimo_snapshot(pasta)

    # Se coletamos um subconjunto, mesclamos com o último snapshot para manter os demais projetos
    todos_projetos = set(config.SONAR_PROJETOS)
    if set(projetos_alvo) < todos_projetos:
        if snap_antigo and "projetos" in snap_antigo:
            keys_novas = {p["key"] for p in snap["projetos"]}
            projetos_preservados = [p for p in snap_antigo["projetos"] if p.get("key") not in keys_novas]
            snap["projetos"].extend(projetos_preservados)
            snap["projetos"].sort(key=lambda p: p.get("key", ""))
            log(f"Mesclados {len(projetos_preservados)} projetos do snapshot anterior ({nome_antigo})")

    for repo in falhas:
        erro = next((p.get("erro") for p in snap["projetos"] if (p.get("repositorio") or p.get("key")) == repo), "")
        alertas.falha(f"SonarCloud {repo}", f"projeto não coletado ({erro})")
    for aviso in snap.get("avisos", []):
        if not any(aviso.startswith(f"{repo}:") for repo in falhas):     # a falha já foi registrada acima
            alertas.aviso("SonarCloud", aviso)

    if snap_antigo and nome_antigo and mesmo_payload(snap, snap_antigo):
        log(f"Snapshot SonarCloud idêntico ao anterior ({nome_antigo}); gravação ignorada ({cliente.requisicoes} requisições)")
        if falhas:
            raise ColetaIncompleta(pasta / nome_antigo, falhas)
        return pasta / nome_antigo

    pasta.mkdir(parents=True, exist_ok=True)
    quando = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M")
    destino = pasta / f"sonar-{quando}.json"
    destino.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"Gravado {destino.name} ({cliente.requisicoes} requisições)")
    for aviso in snap.get("avisos", []):
        log(f"Aviso: {aviso}")
    if falhas:
        raise ColetaIncompleta(destino, falhas)
    return destino


ARQUIVO_ANALISES = PASTA_API / "analises.json"


def carregar_analises(arquivo: Path) -> dict:
    try:
        return json.loads(arquivo.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def pendentes(analises_atuais: dict, registradas: dict, forcar: bool = False) -> dict:
    return {projeto: analise for projeto, analise in analises_atuais.items()
            if analise.get("revisao") and (forcar or (registradas.get(projeto) or {}).get("revisao") != analise["revisao"])}


def executar_pendentes(pasta: Path = PASTA_API, arquivo: Path = ARQUIVO_ANALISES, repos: list[str] | str | None = None,
                       forcar: bool = False, log=print, cliente=None) -> list[str]:
    cliente = cliente or _cliente()
    registradas = carregar_analises(arquivo)
    atuais = {projeto: analise_sonar(cliente, projeto) for projeto in filtrar_projetos_sonar(repos)}
    novos = pendentes(atuais, registradas, forcar)
    if not novos:
        log("Nenhuma análise nova no SonarCloud")
        return []
    nomes = [projeto.split("_", 1)[1] for projeto in novos]
    log(f"Análises novas: {', '.join(nomes)}")
    falha = None
    try:
        executar(pasta, repos=nomes, log=log, cliente=cliente)
    except ColetaIncompleta as erro:
        falha = erro
    com_erro = set(falha.repos) if falha else set()
    for projeto, analise in novos.items():
        if projeto.split("_", 1)[1] not in com_erro:
            registradas[projeto] = analise
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(json.dumps(registradas, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    if falha:
        raise falha
    return nomes


def main() -> int:
    parser = argparse.ArgumentParser(description="Coleta métricas da API do SonarCloud.")
    parser.add_argument("--repos", type=str, default="", help="Repositórios a coletar (ou 'todos')")
    parser.add_argument("--pendentes", action="store_true", help="Só os projetos com análise nova")
    parser.add_argument("--forcar", action="store_true", help="Com --pendentes, coleta todos os pedidos")
    args = parser.parse_args()

    try:
        if args.pendentes:
            executar_pendentes(repos=args.repos, forcar=args.forcar)
        else:
            executar(repos=args.repos)
    except sonar_api.SonarAuthError as erro:
        print(f"Erro de autenticação: {erro}", file=sys.stderr)
        return 2
    except ColetaIncompleta as erro:
        print(f"Coleta incompleta do SonarCloud: {erro}", file=sys.stderr)
        return 1
    except sonar_api.SonarError as erro:
        print(f"Erro ao consultar o SonarCloud: {erro}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
