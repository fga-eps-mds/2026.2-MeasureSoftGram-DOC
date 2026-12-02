"""Testes unitários para o script scripts/verificar_novos_prs.py."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import config
from scripts import verificar_novos_prs as v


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


SERVICE = "2026.2-MeasureSoftGram-Service"


def commit(sha, data="2026-11-06T12:00:00Z", titulo="feat: novo endpoint", autor="dev1"):
    return {"sha": sha, "date": data, "title": titulo, "author": autor}


class MudouTest(unittest.TestCase):
    def test_compara_o_sha(self):
        self.assertTrue(v.mudou({"sha": "aaa"}, commit("bbb")))
        self.assertFalse(v.mudou({"sha": "aaa"}, commit("aaa")))

    def test_sem_cursor_e_mudanca(self):
        self.assertTrue(v.mudou(None, commit("aaa")))
        self.assertTrue(v.mudou({}, commit("aaa")))

    def test_cursor_antigo_do_ultimo_pr_usa_a_data_do_merge(self):
        # estado gravado quando se olhava o último PR: o commit de merge tem a data do merge
        cursor = {"number": 105, "last_merged_at": "2026-11-20T11:29:50Z"}
        self.assertFalse(v.mudou(cursor, commit("aaa", "2026-11-20T11:29:50Z")))
        self.assertTrue(v.mudou(cursor, commit("bbb", "2026-11-21T08:00:00Z")))


class Resp:
    def __init__(self, status=200, corpo=None):
        self.status_code, self._corpo = status, corpo

    def json(self):
        return self._corpo

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class Sessao:
    def __init__(self, resp):
        self.resp, self.chamadas = resp, []

    def get(self, url, params=None, timeout=None):
        self.chamadas.append((url, params))
        return self.resp


class ConsultarUltimoCommitTest(unittest.TestCase):
    def test_le_o_ultimo_commit_da_branch(self):
        s = Sessao(Resp(200, [{"sha": "abc123", "author": {"login": "dev1"},
                               "commit": {"message": "Merge pull request #7\n\ncorpo",
                                          "committer": {"date": "2026-11-21T08:00:00Z"}}}]))
        c = v.consultar_ultimo_commit(s, "fga-eps-mds", SERVICE)
        self.assertEqual(c, {"sha": "abc123", "date": "2026-11-21T08:00:00Z", "title": "Merge pull request #7",
                             "author": "dev1"})
        url, params = s.chamadas[0]
        self.assertTrue(url.endswith(f"/repos/fga-eps-mds/{SERVICE}/commits"))
        self.assertEqual(params, {"sha": "develop", "per_page": 1})

    def test_sem_repositorio_ou_sem_branch(self):
        for status in (404, 409, 422):
            self.assertIsNone(v.consultar_ultimo_commit(Sessao(Resp(status)), "fga-eps-mds", SERVICE))
        self.assertIsNone(v.consultar_ultimo_commit(Sessao(Resp(200, [])), "fga-eps-mds", SERVICE))


class VerificarTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.caminho_estado = Path(self.temp_dir.name) / ".last_pr_state.json"

    def tearDown(self):
        self.temp_dir.cleanup()

    def rodar(self, **kw):
        return v.verificar(repos=[SERVICE], caminho_estado=self.caminho_estado, log=lambda _: None, **kw)

    @patch("scripts.verificar_novos_prs.consultar_ultimo_commit")
    def test_detecta_mudanca_e_grava_o_sha(self, mock_commit):
        mock_commit.return_value = commit("bbb")
        v.salvar_estado({SERVICE: {"sha": "aaa"}}, self.caminho_estado)
        res = self.rodar()
        self.assertTrue(res["houve_novo_pr"])
        self.assertEqual(res["novos_prs"][SERVICE][0]["sha"], "bbb")
        self.assertEqual(v.carregar_estado(self.caminho_estado)[SERVICE]["sha"], "bbb")

    @patch("scripts.verificar_novos_prs.consultar_ultimo_commit")
    def test_sem_mudanca(self, mock_commit):
        mock_commit.return_value = commit("aaa")
        v.salvar_estado({SERVICE: {"sha": "aaa"}}, self.caminho_estado)
        res = self.rodar()
        self.assertFalse(res["houve_novo_pr"])
        self.assertEqual(res["novos_prs"], {})

    @patch("scripts.verificar_novos_prs.consultar_ultimo_commit")
    def test_estado_saida_nao_toca_no_estado_atual(self, mock_commit):
        # no workflow o estado novo fica à parte e só é copiado se o SonarCloud der certo
        mock_commit.return_value = commit("bbb")
        v.salvar_estado({SERVICE: {"sha": "aaa"}}, self.caminho_estado)
        saida = Path(self.temp_dir.name) / "estado-develop.json"
        res = self.rodar(estado_saida=saida)
        self.assertTrue(res["houve_novo_pr"])
        self.assertEqual(v.carregar_estado(self.caminho_estado)[SERVICE]["sha"], "aaa")
        self.assertEqual(v.carregar_estado(saida)[SERVICE]["sha"], "bbb")
        # se a coleta falhou e o estado não foi copiado, a próxima execução vê a mesma mudança
        self.assertTrue(self.rodar(estado_saida=saida)["houve_novo_pr"])

    @patch("scripts.verificar_novos_prs.consultar_ultimo_commit")
    def test_sem_mudanca_nao_grava_estado_saida(self, mock_commit):
        mock_commit.return_value = commit("aaa")
        v.salvar_estado({SERVICE: {"sha": "aaa"}}, self.caminho_estado)
        saida = Path(self.temp_dir.name) / "estado-develop.json"
        self.assertTrue(self.rodar(estado_saida=saida, force=True)["houve_novo_pr"])
        self.assertFalse(saida.exists())

    @patch("scripts.verificar_novos_prs.consultar_ultimo_commit")
    def test_falha_na_consulta_nao_muda_o_estado(self, mock_commit):
        mock_commit.side_effect = RuntimeError("HTTP 502")
        v.salvar_estado({SERVICE: {"sha": "aaa"}}, self.caminho_estado)
        self.assertFalse(self.rodar()["houve_novo_pr"])
        self.assertEqual(v.carregar_estado(self.caminho_estado), {SERVICE: {"sha": "aaa"}})

    @patch("scripts.verificar_novos_prs.consultar_ultimo_commit")
    def test_forcar_coleta_retorna_true_mesmo_sem_mudanca(self, mock_commit):
        mock_commit.return_value = None
        self.assertTrue(self.rodar(force=True)["houve_novo_pr"])


if __name__ == "__main__":
    unittest.main()
