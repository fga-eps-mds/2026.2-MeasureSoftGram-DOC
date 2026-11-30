"""Testes de src/data/decisoes.py: as quatro partes de cada decisão e o link para o gráfico que a embasou."""

import re
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.data import decisoes  # noqa: E402

PAGINAS = {"Gestão ágil": "./zenhub", "Integração contínua": "./processo"}


class DecisoesTest(unittest.TestCase):
    def test_links_do_painel_por_nome_da_pagina(self):
        links = decisoes.links_painel("Gestão ágil › Velocity; integração contínua; Página que não existe", PAGINAS)
        self.assertEqual(links, [("Gestão ágil › Velocity", "./zenhub"), ("integração contínua", "./processo"),
                                 ("Página que não existe", None)])
        self.assertEqual(decisoes.links_painel(float("nan"), PAGINAS), [])

    def test_decisao_completa_tem_as_quatro_partes_e_o_grafico(self):
        aba = pd.DataFrame({"id": ["D8", None], "contexto_e_dado": ["4 saídas", "dado"], "analise": ["sem dono", ""],
                            "decisao": ["squads por US", "decisão"], "resultado": ["18 de 18 US", None],
                            "onde_ver_no_dashboard": ["Gestão ágil › Velocity", "Riscos"]})
        d = decisoes.normalizar(aba, PAGINAS)
        self.assertEqual(list(d["id"]), ["D8", "#2"])
        self.assertTrue(d.loc[0, "completa"])
        self.assertEqual(d.loc[1, "faltando"], ["análise", "resultado", "onde ver no dashboard"])

    def test_aba_sem_as_colunas_novas_aponta_o_que_falta(self):
        d = decisoes.normalizar(pd.DataFrame({"contexto_e_dado": ["c"], "decisao": ["d"], "resultado": ["r"]}), PAGINAS)
        self.assertEqual(d.loc[0, "id"], "#1")
        self.assertEqual(d.loc[0, "faltando"], ["análise", "onde ver no dashboard"])
        self.assertTrue(decisoes.normalizar(pd.DataFrame(), PAGINAS).empty)

    def test_paginas_do_rastreio_sao_os_titulos_do_menu(self):
        from src.components import rastreio
        raiz = Path(__file__).resolve().parents[1]
        menu = re.findall(r'st\.Page\([^)]*?title="([^"]+)"', (raiz / "app.py").read_text(encoding="utf-8"), re.S)
        self.assertEqual(sorted(rastreio.PAGINAS), sorted(menu))
        ondes = re.findall(r'"([^"]+)",\s*"(?:SONAR|ZENHUB|PLANILHA|GITHUB|CALCULADO)"\)',
                           (raiz / "src/metrics/resumo.py").read_text(encoding="utf-8"))
        self.assertTrue(ondes)
        self.assertEqual(sorted(set(ondes) - set(rastreio.PAGINAS)), [])
        self.assertEqual(decisoes.links_painel("Agile EVM e custos › Custos", rastreio.PAGINAS)[0][1], "./agile-evm")


if __name__ == "__main__":
    unittest.main()
