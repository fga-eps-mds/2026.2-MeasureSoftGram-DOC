"""Testes do registro de falhas (scripts/alertas.py) e do passo final que deixa a execução vermelha."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import alerta_falhas as af  # noqa: E402
from scripts import alertas  # noqa: E402

AGORA = datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc)


class RegistroTest(unittest.TestCase):
    def test_grava_e_le_sem_repetir(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "alertas.jsonl"
            with patch.dict(os.environ, {alertas.VARIAVEL: str(arq), "GITHUB_ACTIONS": ""}):
                alertas.falha("GitHub Front", "commits\nnão coletados")
                alertas.falha("GitHub Front", "commits não coletados")
                alertas.aviso("Zenhub", "sprint sem histórico")
            self.assertEqual(alertas.ler(arq), [
                {"nivel": "falha", "fonte": "GitHub Front", "mensagem": "commits não coletados"},
                {"nivel": "aviso", "fonte": "Zenhub", "mensagem": "sprint sem histórico"}])

    def test_sem_variavel_nao_grava_nada(self):
        with patch.dict(os.environ, {alertas.VARIAVEL: "", "GITHUB_ACTIONS": ""}):
            alertas.falha("x", "y")
        self.assertEqual(alertas.ler(None), [])

    def test_passos_com_falha(self):
        amb = {"PASSO_ZENHUB": "failure", "PASSO_SONAR": "skipped", "PASSO_APP_TOKEN": "failure",
               "PASSO_GITHUB": "success"}
        self.assertEqual(af.passos_com_falha(amb), ["zenhub", "app_token"])


class VerificarFalhasTest(unittest.TestCase):
    def rodar(self, ambiente, registros=()):
        with tempfile.TemporaryDirectory() as d:
            arq, resumo = Path(d) / "alertas.jsonl", Path(d) / "resumo.md"
            arq.write_text("".join(json.dumps(r) + "\n" for r in registros), encoding="utf-8")
            amb = {alertas.VARIAVEL: str(arq), "GITHUB_STEP_SUMMARY": str(resumo), "GITHUB_ACTIONS": "", **ambiente}
            with patch.dict(os.environ, amb, clear=False), redirect_stdout(io.StringIO()):
                codigo = af.main()
            return codigo, resumo.read_text(encoding="utf-8")

    def test_tudo_certo_fica_verde(self):
        codigo, texto = self.rodar({"PASSO_ZENHUB": "success", "PASSO_SONAR": "skipped"},
                                   [{"nivel": "aviso", "fonte": "Zenhub", "mensagem": "sprint sem histórico"}])
        self.assertEqual(codigo, 0)                                         # aviso não deixa vermelho
        self.assertIn("Nenhuma falha", texto)
        self.assertIn("sprint sem histórico", texto)

    def test_passo_com_falha_fica_vermelho_e_diz_o_que_conferir(self):
        codigo, texto = self.rodar({"PASSO_ZENHUB": "failure"})
        self.assertEqual(codigo, 1)
        self.assertIn("ZENHUB_API_KEY", texto)

    def test_falha_de_um_repositorio_em_passo_verde_fica_vermelho(self):
        codigo, texto = self.rodar({"PASSO_GITHUB": "success"},
                                   [{"nivel": "falha", "fonte": "GitHub Front", "mensagem": "commits não coletados"}])
        self.assertEqual(codigo, 1)
        self.assertIn("GitHub Front", texto)


class ScriptsRegistramTest(unittest.TestCase):
    """Falhas de um repositório dentro de um passo verde chegam ao alerta."""

    def test_release_sem_sonar_vira_falha(self):
        from tests.test_coleta_releases import SERVICE, SessaoFalsa, SonarFalso, rel
        from scripts import coleta_releases as cr
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            arq = d / "alertas.jsonl"
            kw = dict(pasta_dados=d / "data", agora=AGORA, log=lambda *_: None)
            with patch.dict(os.environ, {alertas.VARIAVEL: str(arq), "GITHUB_ACTIONS": ""}):
                cr.executar(d / "rel", "Service", sessao=SessaoFalsa({SERVICE: []}), cliente=SonarFalso(), **kw)
                cr.executar(d / "rel", "Service", sessao=SessaoFalsa({SERVICE: [rel("v2.1.0")]}),
                            cliente=SonarFalso(erro="HTTP 500"), etapa="coletar", **kw)
            registros = alertas.ler(arq)
        self.assertEqual([(r["nivel"], r["fonte"]) for r in registros], [("falha", f"Releases {SERVICE}")])
        self.assertIn("v2.1.0", registros[0]["mensagem"])


if __name__ == "__main__":
    unittest.main()
