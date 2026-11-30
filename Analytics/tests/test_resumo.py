"""Testes unitários do módulo de resumo executivo (``src/metrics/resumo.py``)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.data.contexto import Contexto
from src.metrics import resumo  # noqa: E402


class ResumoTest(unittest.TestCase):
    def test_risco_identificado_depois_do_fim_some(self):
        riscos = pd.DataFrame([
            {"id": "R01", "identificado_em": "2026-09-01", "exposicao_atual": 10, "status": "Aberto"},
            {"id": "R02", "identificado_em": "2026-10-15", "exposicao_atual": 15, "status": "Aberto"},
            {"id": "R03", "identificado_em": pd.NaT, "exposicao_atual": 8, "status": "Aberto"},
        ])
        fim = pd.Timestamp("2026-10-01")
        out = resumo.riscos_ate(riscos, None, fim)
        self.assertEqual(list(out["id"]), ["R01", "R03"])

    def test_exposicao_vem_da_revisao_anterior_ao_fim(self):
        riscos = pd.DataFrame([
            {"id": "R01", "identificado_em": "2026-08-25", "exposicao_atual": 20, "status": "Aberto"},
            {"id": "R02", "identificado_em": "2026-08-25", "exposicao_atual": 15, "status": "Aberto"},
        ])
        monitoramento = pd.DataFrame([
            {"id_do_risco": "R01", "data_da_revisao": "2026-09-10", "exposicao": 12},
            {"id_do_risco": "R01", "data_da_revisao": "2026-09-20", "exposicao": 16},
            {"id_do_risco": "R01", "data_da_revisao": "2026-10-10", "exposicao": 25},
            {"id_do_risco": "R02", "data_da_revisao": "2026-10-05", "exposicao": 5},
        ])
        fim = pd.Timestamp("2026-09-28")
        out = resumo.riscos_ate(riscos, monitoramento, fim)

        r1 = out[out["id"] == "R01"].iloc[0]
        self.assertEqual(r1["exposicao_atual"], 16)

        r2 = out[out["id"] == "R02"].iloc[0]
        self.assertEqual(r2["exposicao_atual"], 15)

    def test_sem_monitoramento_usa_exposicao_atual(self):
        riscos = pd.DataFrame([
            {"id": "R01", "identificado_em": "2026-08-25", "exposicao_atual": 18, "status": "Aberto"},
        ])
        out_none = resumo.riscos_ate(riscos, None, pd.Timestamp("2026-09-28"))
        self.assertEqual(out_none.iloc[0]["exposicao_atual"], 18)

        out_empty = resumo.riscos_ate(riscos, pd.DataFrame(), pd.Timestamp("2026-09-28"))
        self.assertEqual(out_empty.iloc[0]["exposicao_atual"], 18)

    def test_sem_colunas_comportamento_atual(self):
        riscos_sem_col = pd.DataFrame([{"id": "R01", "exposicao_atual": 12, "status": "Aberto"}])
        out = resumo.riscos_ate(riscos_sem_col, None, pd.Timestamp("2026-09-28"))
        self.assertEqual(len(out), 1)
        self.assertEqual(out.iloc[0]["exposicao_atual"], 12)

    def test_indicadores_leitura_status_atual_da_planilha(self):
        ctx = Contexto(
            agora_utc=pd.Timestamp.now(tz="UTC"),
            hoje=pd.Timestamp("2026-10-01"),
            monitoramento=pd.DataFrame([
                {"id_do_risco": "R01", "data_da_revisao": "2026-09-10", "exposicao": 16},
            ]),
            riscos=pd.DataFrame([
                {"id": "R01", "identificado_em": "2026-08-25", "exposicao_atual": 16, "status": "Aberto"},
            ]),
        )
        filtros = {
            "periodo": (pd.Timestamp("2026-08-24"), pd.Timestamp("2026-09-28")),
            "repos": [],
            "branch": "develop",
            "release": "R1",
            "release_metas": "R3",
        }
        df = resumo.indicadores(ctx, filtros)
        r_item = df[df["indicador"] == "Riscos elevados não encerrados"]
        self.assertFalse(r_item.empty)
        leitura = r_item.iloc[0]["leitura"]
        self.assertIn("status atual da planilha", leitura)


if __name__ == "__main__":
    unittest.main()
