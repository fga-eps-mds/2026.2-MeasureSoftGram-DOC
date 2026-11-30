"""Metas do plano × medido (TASK38.02.03): situação por release, piso por repositório, portão M8 e análise."""

import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402
from src.metrics import metas_medido as mm  # noqa: E402

META = config.QRAPIDS["plano"]["metas"]
NAN = float("nan")


def metricas(**valores):
    """``avaliar_releases()['metricas']`` reduzido: chave → (R1, R2, Atual)."""
    linhas = []
    for chave, (codigo, nome, fator, _) in config.QRAPIDS_METRICAS.items():
        r1, r2, at = valores.get(chave, (.5, .5, .5))
        linhas.append({"chave": chave, "codigo": codigo, "nome": nome, "fator": fator,
                       "tipo_meta": config.QRAPIDS_TIPO_META.get(chave, "Monitorada: sem meta"),
                       "R1": r1, "R2": r2, "Atual": at})
    return pd.DataFrame(linhas)


def restricoes(*linhas):
    return pd.DataFrame([{"indicador": "product_readiness", "metrica": m, "repositorio": r, "valor": v, "piso": .9,
                          "passa": v >= .9, "situacao": "Passa" if v >= .9 else "Abaixo do piso"}
                         for m, r, v in linhas],
                        columns=["indicador", "metrica", "repositorio", "valor", "piso", "passa", "situacao"])


def portao_m8(passa, detalhe):
    return pd.DataFrame([{"portao": "Mediana do test.yml ≤ 5 min em cada repositório",
                          "indicador": "Process Performance", "passa": passa, "detalhe": detalhe}])


class SituacaoTest(unittest.TestCase):
    def test_regras(self):
        self.assertEqual(mm.situacao(.95, .95), mm.ATINGE)
        self.assertEqual(mm.situacao(.95 - 1e-12, .95), mm.ATINGE)       # arredondamento de float
        self.assertEqual(mm.situacao(.94, .95), mm.ABAIXO)
        self.assertEqual(mm.situacao(None, .95), mm.SEM_DADO)
        self.assertEqual(mm.situacao(NAN, .95), mm.SEM_DADO)
        self.assertEqual(mm.situacao(.96, .95, repos_abaixo=[("CLI", .83)]), mm.ABAIXO_PISO)
        self.assertEqual(mm.situacao(.84, .80, parcial=True), mm.PARCIAL)

    def test_m8_vale_o_portao_por_repositorio(self):
        self.assertEqual(mm.situacao(3.9, 5, "<=", portao=False), mm.REPROVA)   # média boa, Front reprova
        self.assertEqual(mm.situacao(3.9, 5, "<=", portao=True), mm.ATINGE)
        self.assertEqual(mm.situacao(6.0, 5, "<=", portao=None), mm.ABAIXO)


class TabelaTest(unittest.TestCase):
    def setUp(self):
        self.met = metricas(
            build_stability=(.82, .93, .93), test_coverage=(.81, .85, 1.0), non_blocking_files=(NAN, NAN, 1.0),
            ci_feedback_time=(1.6, 2.1, 3.9), development_task_completion=(.62, .66, .84))
        vazio = restricoes()
        self.port = {"R1": portao_m8(True, "todos os disponíveis passam"), "R2": portao_m8(False, "reprovam: Front 7,4 min"),
                     "Atual": portao_m8(False, "reprovam: Front 6,8 min")}
        self.rest = {"R1": vazio, "R2": vazio, "Atual": restricoes(("M10", "CLI", .83), ("M10", "Plugin", .88),
                                                                    ("M10", "Core", 1.0))}
        self.t = mm.tabela(self.met, self.port, self.rest, parcial_atual=True).set_index("chave")

    def test_so_metricas_do_plano(self):
        self.assertEqual(set(self.t.index), set(META) | {"ci_feedback_time"})
        self.assertNotIn("comments", self.t.index)   # monitorada não tem meta
        self.assertEqual(self.t.loc["build_stability", "meta"], META["build_stability"])
        self.assertEqual(self.t.loc["ci_feedback_time", "meta"], config.QRAPIDS["plano"]["portao_ci_mediana_min"])

    def test_situacao_por_release(self):
        self.assertEqual(self.t.loc["test_coverage", "situacao_R2"], mm.ABAIXO)
        self.assertEqual(self.t.loc["test_coverage", "situacao_Atual"], mm.ATINGE)
        self.assertEqual(self.t.loc["non_blocking_files", "situacao_R1"], mm.SEM_DADO)
        self.assertTrue(pd.isna(self.t.loc["non_blocking_files", "variacao_R2_Atual"]))
        self.assertEqual(self.t.loc["ci_feedback_time", "situacao_R1"], mm.ATINGE)
        self.assertEqual(self.t.loc["ci_feedback_time", "situacao_Atual"], mm.REPROVA)
        self.assertEqual(self.t.loc["ci_feedback_time", "detalhe_Atual"], "reprovam: Front 6,8 min")
        self.assertEqual(self.t.loc["development_task_completion", "situacao_Atual"], mm.PARCIAL)
        self.assertEqual(self.t.loc["development_task_completion", "situacao_R2"], mm.ABAIXO)

    def test_piso_por_repositorio_aparece_no_detalhe(self):
        # abaixo da meta e abaixo do piso por repositório é vermelho (piso), não amarelo (revisão de 30/11)
        self.assertEqual(self.t.loc["build_stability", "situacao_Atual"], mm.ABAIXO_PISO)
        self.assertEqual(self.t.loc["build_stability", "detalhe_Atual"], "CLI 0,83; Plugin 0,88")
        self.assertEqual(self.t.loc["build_stability", "detalhe_R2"], "")

    def test_piso_reprova_mesmo_com_media_na_meta(self):
        met = metricas(build_stability=(.9, .9, .96))
        rest = {"R1": restricoes(), "R2": restricoes(), "Atual": restricoes(("M10", "CLI", .83))}
        t = mm.tabela(met, {}, rest).set_index("chave")
        self.assertEqual(t.loc["build_stability", "situacao_Atual"], mm.ABAIXO_PISO)

    def test_analise_vem_dos_dados(self):
        textos = mm.analise(self.t.reset_index())
        junto = " ".join(textos)
        self.assertIn("Atual: ", textos[0])
        self.assertIn("M5 Test coverage (0,850 → 1,000)", junto)
        self.assertIn("M10 Build stability está em 0,930, abaixo da meta de 0,95 (faltam 0,02), estável desde a "
                      "R2 (0,930), e abaixo do piso de 0,90 por repositório em CLI 0,83; Plugin 0,88", junto)
        self.assertIn("estável desde a R2", junto)
        self.assertIn("portão de 5 min por repositório reprova (reprovam: Front 6,8 min)", junto)
        self.assertIn("DT Development task completion ainda é parcial: 0,840, já acima da meta de 0,80", junto)
        self.assertIn("Sem dado na R1 e na R2 (sem coleta nessa janela): M6 Non-blocking files", junto)

    def test_abaixo_da_meta_e_do_piso_e_vermelho(self):
        self.assertEqual(mm.situacao(.931, .95, repos_abaixo=[("CLI", .83), ("Plugin", .88), ("Service", .89)]),
                         mm.ABAIXO_PISO)
        self.assertEqual(mm.situacao(.931, .95), mm.ABAIXO)

    def test_sem_dado_lista_as_releases(self):
        met = metricas(non_blocking_files=(NAN, .9, 1.0), complexity=(NAN, NAN, .99))
        textos = " ".join(mm.analise(mm.tabela(met, {}, {})))
        self.assertIn("Sem dado na R1 (sem coleta nessa janela): M6 Non-blocking files", textos)
        self.assertIn("Sem dado na R1 e na R2 (sem coleta nessa janela): M1", textos)

    def test_analise_vazia(self):
        self.assertEqual(mm.analise(pd.DataFrame(columns=mm.COLUNAS)), [])

    def test_analise_m8_acima_do_limite(self):
        met = metricas(ci_feedback_time=(NAN, NAN, 6.0))
        met = met[met["chave"] == "ci_feedback_time"]
        t = mm.tabela(met, {}, {})
        textos = mm.analise(t)
        junto = " ".join(textos)
        self.assertIn("acima do limite de 5 min (passa 1,0 min)", junto)
        self.assertNotIn("faltam", junto)


if __name__ == "__main__":
    unittest.main()
