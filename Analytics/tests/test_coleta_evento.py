from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import alertas
from scripts import coleta_evento as ce
from tests.test_coleta_releases import Resp, SonarFalso

SERVICE = "2026.2-MeasureSoftGram-Service"
SHA = "a" * 40
OUTRO_SHA = "b" * 40
AGORA = datetime(2026, 12, 2, 15, 30, 5, tzinfo=timezone.utc)


class SessaoFalsa:
    def __init__(self, prs=None, status=200):
        self.prs, self.status = prs if prs is not None else [{"number": 42, "merged_at": "2026-12-02T15:00:00Z"}], status

    def get(self, url, params=None, timeout=None):
        return Resp(self.status, self.prs)


class TestValidarAviso(unittest.TestCase):
    def test_aceita_owner_repo_e_nome_curto(self):
        self.assertEqual(ce.validar_aviso(f"fga-eps-mds/{SERVICE}", SHA), (SERVICE, SHA))
        self.assertEqual(ce.validar_aviso(SERVICE, SHA.upper()), (SERVICE, SHA))

    def test_recusa_repositorio_fora_do_config(self):
        for repo in ("fga-eps-mds/outro-repo", "", "2026.2-MeasureSoftGram-DOC"):
            with self.subTest(repo=repo), self.assertRaises(ce.AvisoInvalido):
                ce.validar_aviso(repo, SHA)

    def test_recusa_sha_malformado(self):
        for sha in ("", "abc123", "z" * 40, SHA + "; rm -rf /"):
            with self.subTest(sha=sha), self.assertRaises(ce.AvisoInvalido):
                ce.validar_aviso(SERVICE, sha)


class TestPrDoCommit(unittest.TestCase):
    def test_prefere_o_pr_mergeado(self):
        prs = [{"number": 7, "merged_at": None}, {"number": 9, "merged_at": "2026-12-02T15:00:00Z"}]
        self.assertEqual(ce.pr_do_commit(SessaoFalsa(prs), SERVICE, SHA), 9)

    def test_push_direto_ou_erro_da_api_da_none(self):
        self.assertIsNone(ce.pr_do_commit(SessaoFalsa([]), SERVICE, SHA))
        self.assertIsNone(ce.pr_do_commit(SessaoFalsa(status=403), SERVICE, SHA))


class TestExecutar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.dados, self.eventos = base / "data", base / "data" / "sonar" / "eventos"
        self.alertas = base / "alertas.jsonl"
        self.env = patch.dict(os.environ, {"ALERTAS_COLETA": str(self.alertas)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def rodar(self, sonar, sessao=None):
        return ce.executar(f"fga-eps-mds/{SERVICE}", SHA, pasta_dados=self.dados, pasta_eventos=self.eventos,
                           cliente=sonar, sessao=sessao or SessaoFalsa(), agora=AGORA, log=lambda *_: None)

    def registro(self):
        return json.loads((self.eventos / SERVICE / f"{SHA}.json").read_text(encoding="utf-8"))

    def test_grava_o_json_do_msgram_com_branch_develop_e_registra_o_commit(self):
        destino = self.rodar(SonarFalso(n=3, revisao=SHA))
        self.assertEqual(destino.name, f"fga-eps-mds-{SERVICE}-12-02-2026-15-30-05-develop.json")
        self.assertEqual(len(json.loads(destino.read_text())["components"]), 3)
        reg = self.registro()
        self.assertEqual((reg["situacao"], reg["confere"], reg["pr"], reg["arquivo"]), ("coletado", True, 42, destino.name))

    def test_aviso_repetido_nao_coleta_de_novo(self):
        self.rodar(SonarFalso(revisao=SHA))
        sonar = SonarFalso(revisao=SHA)
        self.assertIsNone(self.rodar(sonar))
        self.assertEqual(sonar.chamadas, [])
        self.assertEqual(len(list(self.dados.glob("*.json"))), 1)

    def test_develop_andou_registra_substituido_sem_gravar_json(self):
        sonar = SonarFalso(revisao=OUTRO_SHA)
        self.assertIsNone(self.rodar(sonar))
        self.assertEqual(self.registro()["situacao"], "substituido")
        self.assertEqual(list(self.dados.glob("*.json")), [])
        self.assertEqual(sonar.chamadas, [])
        self.assertEqual([a["nivel"] for a in alertas.ler(self.alertas)], ["aviso"])

    def test_sem_revisao_no_sonar_grava_e_avisa(self):
        self.rodar(SonarFalso(revisao=None))
        self.assertIsNone(self.registro()["confere"])
        self.assertTrue(any("conferir" in a["mensagem"] for a in alertas.ler(self.alertas)))

    def test_falha_do_sonar_sobe_e_nao_registra(self):
        with self.assertRaises(ce.sonar_api.SonarError):
            self.rodar(SonarFalso(revisao=SHA, erro="fora do ar"))
        self.assertFalse((self.eventos / SERVICE / f"{SHA}.json").exists())


if __name__ == "__main__":
    unittest.main()
