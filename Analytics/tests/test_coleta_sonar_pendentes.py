from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import coleta_sonar as cs

SERVICE = "fga-eps-mds_2026.2-MeasureSoftGram-Service"
FRONT = "fga-eps-mds_2026.2-MeasureSoftGram-Front"


class SonarFalso:
    def __init__(self, revisoes):
        self.revisoes = revisoes

    def get(self, caminho, params):
        return {"analyses": [{"revision": self.revisoes.get(params["project"]), "date": "2026-12-02T15:00:00+0000"}]}


class TestPendentes(unittest.TestCase):
    def test_so_projetos_com_revisao_diferente_da_registrada(self):
        atuais = {SERVICE: {"revisao": "b"}, FRONT: {"revisao": "a"}}
        self.assertEqual(list(cs.pendentes(atuais, {SERVICE: {"revisao": "a"}, FRONT: {"revisao": "a"}})), [SERVICE])

    def test_projeto_sem_analise_fica_de_fora_mesmo_forcando(self):
        self.assertEqual(cs.pendentes({SERVICE: {"revisao": None}}, {}, forcar=True), {})

    def test_forcar_inclui_os_sem_mudanca(self):
        self.assertEqual(list(cs.pendentes({SERVICE: {"revisao": "a"}}, {SERVICE: {"revisao": "a"}}, forcar=True)), [SERVICE])


class TestExecutarPendentes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name)
        self.arquivo = self.pasta / "analises.json"
        self.arquivo.write_text(json.dumps({SERVICE: {"revisao": "a"}, FRONT: {"revisao": "a"}}))

    def tearDown(self):
        self.tmp.cleanup()

    def rodar(self, revisoes):
        return cs.executar_pendentes(self.pasta, self.arquivo, repos="Service, Front",
                                     cliente=SonarFalso(revisoes), log=lambda *_: None)

    def registradas(self):
        return {k: v["revisao"] for k, v in json.loads(self.arquivo.read_text()).items()}

    @patch("scripts.coleta_sonar.executar")
    def test_coleta_so_o_que_mudou_e_registra_a_analise(self, executar):
        self.assertEqual(self.rodar({SERVICE: "b", FRONT: "a"}), ["2026.2-MeasureSoftGram-Service"])
        self.assertEqual(executar.call_args.kwargs["repos"], ["2026.2-MeasureSoftGram-Service"])
        self.assertEqual(self.registradas(), {SERVICE: "b", FRONT: "a"})

    @patch("scripts.coleta_sonar.executar")
    def test_sem_analise_nova_nao_coleta(self, executar):
        self.assertEqual(self.rodar({SERVICE: "a", FRONT: "a"}), [])
        executar.assert_not_called()

    @patch("scripts.coleta_sonar.executar")
    def test_projeto_com_erro_continua_pendente(self, executar):
        executar.side_effect = cs.ColetaIncompleta(self.pasta / "sonar-x.json", ["2026.2-MeasureSoftGram-Front"])
        with self.assertRaises(cs.ColetaIncompleta):
            self.rodar({SERVICE: "b", FRONT: "b"})
        self.assertEqual(self.registradas(), {SERVICE: "b", FRONT: "a"})


if __name__ == "__main__":
    unittest.main()
