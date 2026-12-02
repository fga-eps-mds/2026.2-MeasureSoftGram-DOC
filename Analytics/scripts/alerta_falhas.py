"""Último passo do workflow ``coleta-dados.yml``: deixa a execução vermelha quando algo da coleta falhou.

Os passos de coleta têm ``continue-on-error`` (um não derruba o outro) e cada script segue com os outros
repositórios quando um falha. Sem este passo a execução ficava verde mesmo com dado faltando.

Junta duas fontes:

* o resultado (``outcome``) de cada passo, nas variáveis ``PASSO_<ID>`` (``success``, ``failure``, ``skipped``);
* as falhas e avisos que os scripts registraram em ``ALERTAS_COLETA`` (ver ``scripts/alertas.py``).

Escreve no resumo da execução o que falhou e o que conferir, e termina com código 1 se houve falha.
Avisos só vão para o resumo. Só usa a biblioteca padrão: roda mesmo quando a instalação das dependências falhou.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from scripts import alertas  # noqa: E402

# id do passo no workflow -> (nome do passo, o que conferir)
PASSOS = {
    "deps": ("Instalar dependências", "Analytics/requirements.txt ou o PyPI fora do ar. Nada foi coletado."),
    "verificar": ("Verificar mudanças na develop", "API do GitHub e o GITHUB_TOKEN. Sem esse passo nada foi coletado."),
    "zenhub": ("Coletar do Zenhub", "secret ZENHUB_API_KEY (chave pessoal: deixa de valer quando quem a gerou sai "
                                    "do workspace) e variável ZENHUB_WORKSPACE_ID."),
    "sonar": ("Coletar do SonarCloud", "secret SONAR_TOKEN e as chaves em config.SONAR_PROJETOS. O estado da develop "
                                       "não avançou: a coleta é refeita na próxima execução."),
    "releases": ("JSON das releases novas", "secret SONAR_TOKEN e data/sonar/releases/registro.json."),
    "github": ("Coletar execuções do GitHub Actions", "limite de requisições do GITHUB_TOKEN e o nome dos "
                                                      "repositórios em config.GITHUB_REPOS."),
    "testes": ("Testes dos cálculos", "os dados desta coleta NÃO foram commitados: estão no artefato "
                                      "dados-coleta-<id da execução>, guardado por 7 dias."),
    "commit": ("Commitar os dados", "push recusado (proteção da main ou conflito). A próxima execução coleta de novo."),
    "app_token": ("Gerar token do App para as releases", "variável DOC_APP_CLIENT_ID, secret DOC_APP_PRIVATE_KEY e se "
                                                         "o App msgram-bot está instalado nos repositórios."),
    "anexos": ("Anexar nas releases", "permissão Contents: write do App msgram-bot nos repositórios."),
}


def passos_com_falha(ambiente) -> list[str]:
    return [p for p in PASSOS if ambiente.get(f"PASSO_{p.upper()}") == "failure"]


def resumo(passos: list[str], registros: list[dict]) -> str:
    falhas = [r for r in registros if r["nivel"] == "falha"]
    avisos = [r for r in registros if r["nivel"] == "aviso"]
    linhas = ["### Falhas e avisos"]
    if not passos and not falhas:
        linhas.append("Nenhuma falha.")
    for p in passos:
        nome, conferir = PASSOS[p]
        linhas.append(f"- :x: **{nome}** falhou. Conferir: {conferir}")
    linhas += [f"- :x: **{f['fonte']}**: {f['mensagem']}" for f in falhas]
    if avisos:
        linhas += ["", "Avisos:"] + [f"- :warning: {a['fonte']}: {a['mensagem']}" for a in avisos]
    return "\n".join(linhas) + "\n"


def main() -> int:
    passos = passos_com_falha(os.environ)
    registros = alertas.ler(os.environ.get(alertas.VARIAVEL))
    texto = resumo(passos, registros)
    print(texto)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(texto)
    if passos or any(r["nivel"] == "falha" for r in registros):
        print("::error title=Coleta de dados::a coleta teve falhas; ver o resumo da execução")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
