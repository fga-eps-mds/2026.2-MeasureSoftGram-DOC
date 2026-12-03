from __future__ import annotations

import unittest

import config
from scripts import repositorios as v


class NormalizarRepositoriosTest(unittest.TestCase):
    def test_todos_retorna_lista_completa(self):
        self.assertEqual(v.normalizar_repositorios("todos"), list(config.GITHUB_REPOS))
        self.assertEqual(v.normalizar_repositorios(""), list(config.GITHUB_REPOS))
        self.assertEqual(v.normalizar_repositorios(None), list(config.GITHUB_REPOS))

    def test_nomes_curtos(self):
        res = v.normalizar_repositorios("Service, Front")
        self.assertIn("2026.2-MeasureSoftGram-Service", res)
        self.assertIn("2026.2-MeasureSoftGram-Front", res)
        self.assertEqual(len(res), 2)

    def test_nomes_completos(self):
        res = v.normalizar_repositorios("2026.2-MeasureSoftGram-Service")
        self.assertEqual(res, ["2026.2-MeasureSoftGram-Service"])

    def test_com_prefixo_org(self):
        res = v.normalizar_repositorios("fga-eps-mds_2026.2-MeasureSoftGram-Core")
        self.assertEqual(res, ["2026.2-MeasureSoftGram-Core"])
