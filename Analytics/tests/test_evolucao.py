"""Evolução no semestre (TASK38.01.03): velocidade, cobertura e defeitos por release."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.metrics import evolucao  # noqa: E402

JAN = {"R1": (pd.Timestamp("2026-08-24"), pd.Timestamp("2026-09-28")),
       "R2": (pd.Timestamp("2026-09-29"), pd.Timestamp("2026-10-26")),
       "R3": (pd.Timestamp("2026-10-27"), pd.Timestamp("2026-11-29"))}


def sprint(rotulo, fim_utc, status, sp):
    return {"sprint_label": rotulo, "end_date": pd.Timestamp(fim_utc, tz="UTC"), "status": status, "velocity": sp}


def issue(numero, criada, fechada=None, tipo=None, labels=None, titulo="x", pr=False):
    return {"repositorio": "2026.2-MeasureSoftGram-DOC", "number": numero, "title": titulo, "type": tipo,
            "labels": labels or [], "is_pull_request": pr,
            "created_at": pd.Timestamp(criada, tz="UTC"),
            "closed_at": pd.Timestamp(fechada, tz="UTC") if fechada else pd.NaT}


class JanelasTest(unittest.TestCase):
    def test_r3_e_a_janela_atual_do_plano(self):
        j = evolucao.janelas("2026-11-29")
        self.assertEqual(list(j), ["R1", "R2", "R3"])
        self.assertEqual(j["R3"], (pd.Timestamp("2026-10-27"), pd.Timestamp("2026-11-29")))
        self.assertEqual(evolucao.janelas("2026-12-15")["R3"][1], pd.Timestamp("2026-11-30"))

    def test_janelas_limitadas_por_hoje_sem_r3(self):
        j = evolucao.janelas("2026-10-10")
        self.assertEqual(list(j), ["R1", "R2"])
        self.assertEqual(j["R1"], (pd.Timestamp("2026-08-24"), pd.Timestamp("2026-09-28")))
        self.assertEqual(j["R2"], (pd.Timestamp("2026-09-29"), pd.Timestamp("2026-10-10")))
        self.assertNotIn("R3", j)
        ctx = SimpleNamespace(hoje=pd.Timestamp("2026-10-10"), zh_sprints=pd.DataFrame(),
                              sonar_serie=pd.DataFrame(), gh_issues_coleta=pd.DataFrame())
        r = evolucao.calcular(ctx, {})
        self.assertEqual(list(r["janelas"]), ["R1", "R2"])
        self.assertEqual(len(r["tabela"]), 7)


class VelocidadeTest(unittest.TestCase):
    def setUp(self):
        self.s = pd.DataFrame([
            # termina 28/09 02:59 UTC = 27/09 23:59 em Brasília: ainda é R1
            sprint("S3", "2026-09-28 02:59", "concluída", 2),
            sprint("S4", "2026-10-05 02:59", "concluída", 0),
            sprint("S6", "2026-10-19 02:59", "concluída", 6),
            sprint("S10", "2026-11-16 02:59", "concluída", 30),
            sprint("S11", "2026-11-23 02:59", "concluída", 10),
            sprint("S12", "2026-11-30 02:59", "em andamento", 4),
            sprint("S13", "2026-12-07 02:59", "futura", None),
        ])

    def test_sprint_entra_na_release_em_que_termina_no_horario_local(self):
        v = evolucao.velocidade(self.s, JAN)
        self.assertEqual(v["R1"]["sprints"], ["S3"])
        self.assertEqual(v["R2"]["sprints"], ["S4", "S6"])
        self.assertEqual(v["R3"]["sprints"], ["S10", "S11", "S12"])

    def test_media_so_das_concluidas_e_total_com_a_em_andamento(self):
        v = evolucao.velocidade(self.s, JAN)["R3"]
        self.assertEqual(v["media"], 20.0)
        self.assertEqual(v["total"], 44.0)
        self.assertEqual((v["concluidas"], v["em_andamento"]), (2, 1))
        self.assertEqual(v["maior"]["sprint"], "S10")

    def test_sem_sprints(self):
        v = evolucao.velocidade(pd.DataFrame(), JAN)
        self.assertIsNone(v["R1"]["media"])
        self.assertEqual(v["R2"]["concluidas"], 0)


class SonarTest(unittest.TestCase):
    def test_ultimo_dia_ate_o_fim_e_so_a_branch_do_plano(self):
        linhas = []
        for repo, dia, valor in [("A", "2026-09-20", 80), ("B", "2026-09-25", 90), ("A", "2026-10-20", 85),
                                 ("A", "2026-11-20", 95)]:
            linhas.append({"repositorio": repo, "branch": "develop", "metrica": "coverage",
                           "dia": pd.Timestamp(dia), "valor": valor})
        linhas.append({"repositorio": "A", "branch": "main", "metrica": "coverage",
                       "dia": pd.Timestamp("2026-09-27"), "valor": 0})
        c = evolucao.no_fim(pd.DataFrame(linhas), "coverage", JAN, branch="develop")
        self.assertEqual(c["R1"]["valor"], 85.0)            # (80 + 90) / 2
        self.assertEqual(c["R1"]["repos"], 2)
        self.assertEqual(c["R2"]["valor"], 87.5)            # A já com 85, B mantém 90
        self.assertEqual(c["R3"]["dia"], pd.Timestamp("2026-11-20"))

    def test_sem_serie(self):
        self.assertIsNone(evolucao.no_fim(None, "coverage", JAN)["R1"]["valor"])


class DefeitosTest(unittest.TestCase):
    def setUp(self):
        self.i = pd.DataFrame([
            issue(1, "2026-09-10", "2026-10-01", tipo="Bug"),                # R1, corrigido na R2
            issue(2, "2026-09-29 02:00", None, labels=["bug"]),              # 28/09 23:00 local: R1, aberto
            issue(3, "2026-10-05", "2026-10-06", titulo="[BUG05.01] falha"),  # R2
            issue(4, "2026-11-01", None, tipo="Task"),                       # não é bug
            issue(5, "2026-11-02", "2026-11-03", tipo="Bug", pr=True),       # PR não conta
            issue(6, "2026-11-10", None, tipo="bug"),                        # R3, aberto
        ])

    def test_identifica_bug_por_tipo_rotulo_ou_titulo_sem_prs(self):
        self.assertEqual(sorted(evolucao.issues_de_bug(self.i)["number"]), [1, 2, 3, 6])

    def test_registrados_corrigidos_e_abertos_no_fim(self):
        d = evolucao.defeitos(self.i, JAN)
        self.assertEqual(d["R1"], {"registrados": 2, "corrigidos": 0, "abertos_no_fim": 2})
        self.assertEqual(d["R2"], {"registrados": 1, "corrigidos": 2, "abertos_no_fim": 1})
        self.assertEqual(d["R3"], {"registrados": 1, "corrigidos": 0, "abertos_no_fim": 2})

    def test_sem_issues(self):
        d = evolucao.defeitos(None, JAN)
        self.assertIsNone(d["R2"]["registrados"])
        self.assertEqual(d["R2"], {"registrados": None, "corrigidos": None, "abertos_no_fim": None})
        d_vazio = evolucao.defeitos(pd.DataFrame(), JAN)
        self.assertIsNone(d_vazio["R1"]["registrados"])
        self.assertEqual(d_vazio["R1"], {"registrados": None, "corrigidos": None, "abertos_no_fim": None})

    def test_issues_sem_bug_devolve_zero(self):
        df = pd.DataFrame([issue(1, "2026-10-01", tipo="Task", titulo="Refatoração")])
        d = evolucao.defeitos(df, JAN)
        self.assertEqual(d["R1"], {"registrados": 0, "corrigidos": 0, "abertos_no_fim": 0})
        self.assertEqual(d["R2"], {"registrados": 0, "corrigidos": 0, "abertos_no_fim": 0})
        self.assertEqual(d["R3"], {"registrados": 0, "corrigidos": 0, "abertos_no_fim": 0})


class MontagemTest(unittest.TestCase):
    def setUp(self):
        self.vel = {"R1": {"media": 0.0, "total": 0.0, "maior": None, "sprints": ["S1"]},
                    "R2": {"media": 2.0, "total": 4.0, "maior": {"sprint": "S5", "sp": 4.0, "parcela": 1.0},
                           "sprints": ["S4", "S5"]},
                    "R3": {"media": 20.0, "total": 60.0, "maior": {"sprint": "S9", "sp": 40.0, "parcela": 2 / 3},
                           "sprints": ["S8", "S9", "S10"]}}
        self.cob = {"R1": {"valor": None}, "R2": {"valor": 80.0}, "R3": {"valor": 90.0}}
        self.dfs = {"R1": {"registrados": 1, "corrigidos": 0, "abertos_no_fim": 1},
                    "R2": {"registrados": 3, "corrigidos": 2, "abertos_no_fim": 2},
                    "R3": {"registrados": 5, "corrigidos": 6, "abertos_no_fim": 1}}
        self.bs = {"R1": {"valor": 10.0}, "R2": {"valor": 5.0}, "R3": {"valor": 0.0}}
        self.tab = evolucao.montar(self.vel, self.cob, self.dfs, self.bs)

    def test_tabela_tem_os_tres_eixos_e_none_sem_dado(self):
        self.assertEqual(list(self.tab.columns), evolucao.COLUNAS)
        for ind in evolucao.PRINCIPAIS:
            self.assertIn(ind, set(self.tab["indicador"]))
        cob = self.tab[self.tab["indicador"] == "Cobertura de testes"].iloc[0]
        self.assertTrue(pd.isna(cob["R1"]))
        self.assertEqual(cob["R3"], 90.0)

    def test_analise_sai_dos_numeros(self):
        texto = " ".join(evolucao.analise(self.tab, self.vel, JAN, "2026-11-30"))
        self.assertIn("0,0 (R1) → 2,0 (R2) → 20,0 (R3)", texto)
        self.assertIn("R1 sem story points concluídos", texto)
        self.assertIn("Na R2, 100%", texto)
        self.assertIn("Na R3, 67%", texto)
        self.assertIn("subiu 10,0 p.p. entre R2 e R3", texto)
        self.assertIn("Em aberto no fim de cada janela: 1 (R1) → 2 (R2) → 1 (R3)", texto)
        self.assertIn("ainda não fechou", texto)

    def test_analise_sem_aviso_de_r3_parcial_quando_fechou(self):
        jan = {**JAN, "R3": (JAN["R3"][0], pd.Timestamp("2026-11-30"))}
        self.assertNotIn("ainda não fechou", " ".join(evolucao.analise(self.tab, self.vel, jan, "2026-11-30")))

    def test_analise_sem_frase_de_defeitos_quando_tudo_none(self):
        dfs_none = {r: {"registrados": None, "corrigidos": None, "abertos_no_fim": None} for r in evolucao.RELEASES}
        tab = evolucao.montar(self.vel, self.cob, dfs_none, self.bs)
        texto = " ".join(evolucao.analise(tab, self.vel, JAN, "2026-11-30"))
        self.assertNotIn("Defeitos registrados no GitHub", texto)


class CalcularTest(unittest.TestCase):
    def test_contexto_vazio_nao_quebra(self):
        ctx = SimpleNamespace(hoje=pd.Timestamp("2026-11-29"), zh_sprints=pd.DataFrame(),
                              sonar_serie=pd.DataFrame(), gh_issues_coleta=pd.DataFrame())
        r = evolucao.calcular(ctx, {})
        self.assertEqual(len(r["tabela"]), 7)
        self.assertTrue(r["tabela"][["R1", "R2", "R3"]].isna().all().all())


if __name__ == "__main__":
    unittest.main()
