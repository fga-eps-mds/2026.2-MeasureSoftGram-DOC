"""Testes unitários do Canvas Analytics (``src/metrics/canvas.py``)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.components import rastreio
from src.metrics import agile, canvas, fluxo, qrapids  # noqa: E402


def _df_resumo(linhas: list[tuple]) -> pd.DataFrame:
    cols = ["dimensao", "indicador", "valor", "status", "leitura", "onde", "fonte"]
    return pd.DataFrame(linhas, columns=cols) if linhas else pd.DataFrame(columns=cols)


class CanvasTest(unittest.TestCase):
    def test_sem_streamlit_no_modulo(self):
        fonte = (Path(__file__).resolve().parents[1] / "src" / "metrics" / "canvas.py").read_text(encoding="utf-8")
        self.assertNotIn("import streamlit", fonte)

    def test_janelas_datas_e_limite_r3(self):
        jan_antes = canvas.janelas(pd.Timestamp("2026-11-15"))
        self.assertEqual(jan_antes["R1"], (pd.Timestamp("2026-08-24"), pd.Timestamp("2026-09-28")))
        self.assertEqual(jan_antes["R2"], (pd.Timestamp("2026-09-29"), pd.Timestamp("2026-10-26")))
        self.assertEqual(jan_antes["R3"], (pd.Timestamp("2026-10-27"), pd.Timestamp("2026-11-15")))

        jan_depois = canvas.janelas(pd.Timestamp("2026-12-10"))
        self.assertEqual(jan_depois["R3"], (pd.Timestamp("2026-10-27"), pd.Timestamp("2026-11-30")))

    def test_montar_prefixos_ausencias_e_ordem(self):
        r1 = _df_resumo([
            ("Processo", "Sucesso da CI (testes)", "80%", "warning", "leitura R1", "Integração contínua", "GITHUB"),
            ("Entrega", "SPI da Release 01", "0,90", "warning", "meta R1", "Agile EVM e custos", "CALCULADO"),
        ])
        r2 = _df_resumo([
            ("Qualidade", "Cobertura (média dos repositórios)", "86,0%", "good", "ok R2", "Qualidade técnica", "SONAR"),
            ("Entrega", "SPI da Release 02", "0,95", "good", "meta R2", "Agile EVM e custos", "CALCULADO"),
            ("Processo", "Sucesso da CI (testes)", "90%", "warning", "leitura R2", "Integração contínua", "GITHUB"),
        ])
        r3 = _df_resumo([
            ("Qualidade", "Cobertura (média dos repositórios)", "91,2%", "good", "meta ≥ 90%",
             "Qualidade técnica", "SONAR"),
            ("Entrega", "SPI da Release 03", "1,02", "good", "EV ÷ PV · meta ≥ 0,95", "Agile EVM e custos", "CALCULADO"),
        ])
        df = canvas.montar({"R1": r1, "R2": r2, "R3": r3})

        # Ordem dos blocos respeitada: tecnica (Produto) → evm (Projeto) → ci (Processo)
        self.assertEqual(list(df["bloco"]), ["tecnica", "evm", "ci"])

        # Indicador ausente na R1 vira None; status e leitura vêm da R3
        cob = df[df["bloco"] == "tecnica"].iloc[0]
        self.assertIsNone(cob["R1"])
        self.assertEqual((cob["R2"], cob["R3"]), ("86,0%", "91,2%"))
        self.assertEqual((cob["status"], cob["leitura"], cob["onde"]),
                         ("good", "meta ≥ 90%", "Qualidade técnica"))

        # "SPI da Release 01" e "SPI da Release 03" caem na mesma linha com o nome da R3
        spi = df[df["bloco"] == "evm"].iloc[0]
        self.assertEqual(spi["indicador"], "SPI da Release 03")
        self.assertEqual((spi["R1"], spi["R2"], spi["R3"]), ("0,90", "0,95", "1,02"))
        self.assertEqual((spi["status"], spi["leitura"]), ("good", "EV ÷ PV · meta ≥ 0,95"))

        # R3 sem a linha → status="unavailable", leitura="sem dado na R3", nome e onde da última janela (R2)
        ci = df[df["bloco"] == "ci"].iloc[0]
        self.assertEqual(ci["indicador"], "Sucesso da CI (testes)")
        self.assertEqual((ci["R1"], ci["R2"], ci["R3"]), ("80%", "90%", None))
        self.assertEqual((ci["status"], ci["leitura"], ci["onde"]),
                         ("unavailable", "sem dado na R3", "Integração contínua"))

    def test_montar_dict_sem_r2_ou_vazio_nao_quebra(self):
        r1 = _df_resumo([("Riscos", "Decisões baseadas em dados", "2", "neutral", "l1", "Decisões gerenciais", "PLANILHA")])
        r3 = _df_resumo([("Riscos", "Decisões baseadas em dados", "5", "good", "meta ≥ 5", "Decisões gerenciais", "PLANILHA")])
        df = canvas.montar({"R1": r1, "R3": r3})
        self.assertEqual(len(df), 1)
        self.assertEqual((df.loc[0, "R1"], df.loc[0, "R2"], df.loc[0, "R3"]), ("2", None, "5"))
        self.assertTrue(canvas.montar({}).empty)

    def test_linhas_qrapids_mapeia_status_nan_e_vazio(self):
        vazio = canvas.linhas_qrapids(pd.DataFrame())
        self.assertTrue(vazio.empty)
        self.assertEqual(list(vazio.columns), canvas.COLUNAS)

        ind = pd.DataFrame([
            {"nome": "Product Quality", "R1": 0.98, "R2": 0.993, "Atual": 0.996,
             "meta": 0.99, "situacao": qrapids.STATUS["verde"]},
            {"nome": "Blocking", "R1": float("nan"), "R2": 0.92, "Atual": 0.93,
             "meta": 0.95, "situacao": qrapids.STATUS["amarelo"]},
            {"nome": "Process Performance", "R1": 0.50, "R2": 0.40, "Atual": 0.35,
             "meta": 0.60, "situacao": qrapids.STATUS["vermelho"]},
            {"nome": "Product Readiness", "R1": 0.80, "R2": 0.85, "Atual": float("nan"),
             "meta": 0.89, "situacao": "Parcial"},
            {"nome": "Outro", "R1": None, "R2": None, "Atual": None,
             "meta": 0.90, "situacao": qrapids.STATUS["sem"]},
        ])
        out = canvas.linhas_qrapids(ind)
        self.assertEqual(list(out["status"]), ["good", "warning", "critical", "neutral", "unavailable"])
        self.assertEqual((out.loc[0, "R1"], out.loc[0, "R2"], out.loc[0, "R3"]), ("0,98", "0,99", "1,00"))
        self.assertIsNone(out.loc[1, "R1"])
        self.assertIsNone(out.loc[3, "R3"])
        self.assertEqual(out.loc[0, "leitura"], "meta ≥ 0,99")
        self.assertEqual(out.loc[0, "onde"], "Qualidade (Q-Rapids)")

    def test_linhas_fluxo(self):
        self.assertTrue(canvas.linhas_fluxo(pd.DataFrame(), {}, False).empty)
        snap = {
            "issues": {
                "T1": {"issue_id": "T1", "number": 1, "title": "T1", "repository": "2026.2-MeasureSoftGram-Core",
                       "state": "CLOSED", "created_at": "2026-09-01T12:00:00Z", "closed_at": "2026-09-05T12:00:00Z",
                       "is_pull_request": False, "estimate": None, "issue_type": "Task", "parent_id": None,
                       "pipeline": "Closed", "pipeline_moved_at": None, "url": ""},
            },
            "sprints": [], "releases": [],
        }
        uni, _ = agile.universo_issues(snap)
        itens = fluxo.itens_de_fluxo(uni, transferencias={"T1": [{"em": "2026-09-03T12:00:00Z", "para": "In Progress"}]})
        jan = canvas.janelas(pd.Timestamp("2026-11-15"))
        out = canvas.linhas_fluxo(itens, jan, coletado=True)
        self.assertEqual(len(out), 3)
        self.assertEqual(list(out["R1"]), ["1", "4,0", "2,0"])
        self.assertEqual(out.loc[0, "R2"], "0")
        self.assertIsNone(out.loc[1, "R2"])
        self.assertIsNone(out.loc[2, "R2"])

    def test_situacao_blocos(self):
        linhas = pd.DataFrame([
            {"bloco": "tecnica", "status": "good"},
            {"bloco": "tecnica", "status": "warning"},
            {"bloco": "evm", "status": "critical"},
            {"bloco": "evm", "status": "good"},
            {"bloco": "fluxo", "status": "neutral"},
            {"bloco": "fluxo", "status": "unavailable"},
        ])
        self.assertEqual(canvas.situacao_blocos(linhas),
                         {"tecnica": "warning", "evm": "critical", "fluxo": "neutral"})

    def test_alerta_sintese_r3_vazio(self):
        st, msg = canvas.alerta_sintese(pd.DataFrame())
        self.assertEqual(st, "unavailable")
        st_none, _ = canvas.alerta_sintese(None)
        self.assertEqual(st_none, "unavailable")

        df_ok = pd.DataFrame([{"indicador": "X", "status": "good"}])
        self.assertIsNone(canvas.alerta_sintese(df_ok))

    def test_janelas_hoje_antes_do_fim_do_r2(self):
        hoje = pd.Timestamp("2026-10-15")
        jan = canvas.janelas(hoje)
        self.assertEqual(jan["R1"], (pd.Timestamp("2026-08-24"), pd.Timestamp("2026-09-28")))
        self.assertEqual(jan["R2"], (pd.Timestamp("2026-09-29"), hoje))
        self.assertLessEqual(jan["R2"][1], hoje)
        self.assertNotIn("R3", jan)

    def test_montar_casamento_tuplas_blocos_e_indisponibilidade(self):
        r1 = _df_resumo([
            ("Qualidade", "Cobertura (média dos repositórios)", "80%", "warning", "leitura R1", "Qualidade técnica", "SONAR"),
            ("Entrega", "SPI da Release 01", "0,90", "warning", "meta R1", "Agile EVM e custos", "CALCULADO"),
            ("Riscos", "Riscos elevados não encerrados", "1", "warning", "1 elevado", "Riscos", "PLANILHA"),
        ])
        r3 = _df_resumo([
            ("Qualidade", "Cobertura de testes", None, "unavailable", "sem métricas do SonarCloud", "Qualidade técnica", "SONAR"),
            ("Qualidade", "Segurança (pior repositório, Sonar)", "B", "warning", "rating B", "Qualidade técnica", "SONAR"),
            ("Entrega", "SPI (prazo)", None, "unavailable", "sem sprints do Zenhub na release", "Agile EVM e custos", "ZENHUB"),
            ("Riscos", "Plano de riscos", None, "unavailable", "aba Riscos não lida", "Riscos", "PLANILHA"),
        ])
        df = canvas.montar({"R1": r1, "R3": r3})

        cob = df[df["bloco"] == "tecnica"].iloc[0]
        self.assertEqual(cob["indicador"], "Cobertura de testes")
        self.assertEqual(cob["R1"], "80%")
        self.assertIsNone(cob["R3"])
        self.assertEqual(cob["status"], "unavailable")
        self.assertEqual(cob["leitura"], "sem métricas do SonarCloud")

        sec = df[df["indicador"] == "Segurança (pior repositório, Sonar)"].iloc[0]
        self.assertEqual(sec["bloco"], "tecnica")
        self.assertEqual(sec["status"], "warning")

        spi = df[df["bloco"] == "evm"].iloc[0]
        self.assertEqual(spi["indicador"], "SPI (prazo)")
        self.assertEqual(spi["R1"], "0,90")
        self.assertIsNone(spi["R3"])
        self.assertEqual(spi["status"], "unavailable")
        self.assertEqual(spi["leitura"], "sem sprints do Zenhub na release")

        risc = df[df["bloco"] == "riscos"].iloc[0]
        self.assertEqual(risc["indicador"], "Plano de riscos")
        self.assertEqual(risc["R1"], "1")
        self.assertIsNone(risc["R3"])
        self.assertEqual(risc["status"], "unavailable")
        self.assertEqual(risc["leitura"], "aba Riscos não lida")

    def test_linhas_uso_ia_vazio(self):
        vazio_none = canvas.linhas_uso_ia(None, {})
        self.assertTrue(vazio_none.empty)
        self.assertEqual(list(vazio_none.columns), canvas.COLUNAS)

        vazio_df = canvas.linhas_uso_ia(pd.DataFrame(), {})
        self.assertTrue(vazio_df.empty)
        self.assertEqual(list(vazio_df.columns), canvas.COLUNAS)

    def test_linhas_uso_ia_contagem_por_janela(self):
        evid = pd.DataFrame([
            {"data": "2026-09-10", "resultado": "aceito"},
            {"data": "2026-09-28", "resultado": "descartado"},
            {"data": "2026-10-10", "resultado": "aceito"},
            {"data": "2026-11-05", "resultado": "aceito"},
            {"data": "2026-11-10", "resultado": "descartado"},
            {"data": "2026-11-15", "resultado": "aceito"},
        ])
        jan = canvas.janelas(pd.Timestamp("2026-11-30"))
        df = canvas.linhas_uso_ia(evid, jan)
        self.assertEqual(len(df), 3)
        self.assertEqual(list(df["indicador"]), ["Usos registrados", "Aceitos", "Descartados"])

        reg = df[df["indicador"] == "Usos registrados"].iloc[0]
        self.assertEqual((reg["R1"], reg["R2"], reg["R3"]), ("2", "1", "3"))
        self.assertEqual(reg["status"], "neutral")
        self.assertEqual(reg["bloco"], "uso_ia")
        self.assertEqual(reg["titulo_bloco"], "Uso de IA")
        self.assertEqual(reg["onde"], "Uso de IA")

        aceitos = df[df["indicador"] == "Aceitos"].iloc[0]
        self.assertEqual((aceitos["R1"], aceitos["R2"], aceitos["R3"]), ("1", "1", "2"))

        desc = df[df["indicador"] == "Descartados"].iloc[0]
        self.assertEqual((desc["R1"], desc["R2"], desc["R3"]), ("1", "0", "1"))

    def test_linhas_uso_ia_janela_ausente(self):
        evid = pd.DataFrame([
            {"data": "2026-09-10", "resultado": "aceito"},
            {"data": "2026-10-10", "resultado": "descartado"},
        ])
        jan = canvas.janelas(pd.Timestamp("2026-10-15"))
        self.assertNotIn("R3", jan)
        df = canvas.linhas_uso_ia(evid, jan)
        self.assertEqual(len(df), 3)

        reg = df[df["indicador"] == "Usos registrados"].iloc[0]
        self.assertEqual(reg["R1"], "1")
        self.assertEqual(reg["R2"], "1")
        self.assertIsNone(reg["R3"])

        aceitos = df[df["indicador"] == "Aceitos"].iloc[0]
        self.assertEqual(aceitos["R1"], "1")
        self.assertEqual(aceitos["R2"], "0")
        self.assertIsNone(aceitos["R3"])

    def test_paginas_rastreio_correspondem_a_url_path_app(self):
        app_texto = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
        for nome, url in rastreio.PAGINAS.items():
            if url.startswith("./"):
                path = url.removeprefix("./")
                esperado = f'url_path="{path}"'
                self.assertIn(
                    esperado,
                    app_texto,
                    f"Entrada rastreio.PAGINAS['{nome}'] = '{url}' não corresponde a {esperado} em app.py",
                )
        self.assertEqual(rastreio.PAGINAS["Decisões gerenciais"], "./decisoes")
        self.assertEqual(rastreio.PAGINAS["Agile EVM e custos"], "./agile-evm")
        self.assertEqual(rastreio.PAGINAS["Canvas Analytics"], "./canvas")


if __name__ == "__main__":
    unittest.main()


def _linha(bloco, indicador, r1, r2, r3):
    return {"bloco": bloco, "eixo": "", "titulo_bloco": "", "indicador": indicador, "R1": r1, "R2": r2, "R3": r3,
            "status": "neutral", "leitura": "", "onde": ""}


class SinteseTest(unittest.TestCase):
    def test_valor_comparavel_formatos_do_canvas(self):
        self.assertEqual(canvas.valor_comparavel("86,5%"), 86.5)
        self.assertEqual(canvas.valor_comparavel("0,78"), 0.78)
        self.assertEqual(canvas.valor_comparavel("5 de 13"), 5.0)
        self.assertEqual(canvas.valor_comparavel("1.234"), 1234.0)
        self.assertEqual(canvas.valor_comparavel("A"), 5.0)
        self.assertEqual(canvas.valor_comparavel("E"), 1.0)
        self.assertIsNone(canvas.valor_comparavel(None))
        self.assertIsNone(canvas.valor_comparavel(float("nan")))
        self.assertIsNone(canvas.valor_comparavel("sem dado"))

    def test_comparar_semestre_sentido_de_cada_indicador(self):
        linhas = pd.DataFrame([
            _linha("tecnica", "Cobertura (média dos repositórios)", "86,5%", "91,0%", "95,3%"),
            _linha("tecnica", "Duplicação (pior repositório)", "1,5%", "3,9%", "0,0%"),
            _linha("tecnica", "Segurança (pior repositório, Sonar)", "E", "E", "A"),
            _linha("riscos", "Riscos elevados não encerrados", "5 de 13", "6 de 15", "6 de 15"),
            _linha("fluxo", "Cycle time (mediana, dias)", "4,3", "5,9", "7,0"),
            _linha("qrapids", "Product Quality", "0,99", "0,99", "0,99"),
        ])
        c = canvas.comparar_semestre(linhas).set_index("indicador")["leitura"].to_dict()
        self.assertEqual(c["Cobertura (média dos repositórios)"], "melhorou")
        self.assertEqual(c["Duplicação (pior repositório)"], "melhorou")
        self.assertEqual(c["Segurança (pior repositório, Sonar)"], "melhorou")
        self.assertEqual(c["Riscos elevados não encerrados"], "piorou")
        self.assertEqual(c["Cycle time (mediana, dias)"], "piorou")
        self.assertEqual(c["Product Quality"], "igual")

    def test_comparar_semestre_fora_sem_direcao_ou_sem_dois_pontos(self):
        linhas = pd.DataFrame([
            _linha("escopo", "Escopo da release", "0 → 28 SP", "15 → 59 SP", "60 → 133 SP"),
            _linha("uso_ia", "Usos registrados", "3", "6", "14"),
            _linha("tecnica", "Bugs abertos", None, None, "2"),
            _linha("ci", "Sucesso da CI (testes)", "82%", "92%", None),
        ])
        self.assertTrue(canvas.comparar_semestre(linhas).empty)
        self.assertTrue(canvas.comparar_semestre(None).empty)

    def test_comparar_semestre_usa_r2_sem_r1_e_tira_o_nome_da_release(self):
        linhas = pd.DataFrame([
            _linha("escopo", "Taxa de conclusão das sprints", None, "4%", "38%"),
            _linha("evm", "SPI da Release 03", "0,00", "0,08", "0,78"),
        ])
        c = canvas.comparar_semestre(linhas)
        taxa = c[c["indicador"] == "Taxa de conclusão das sprints"].iloc[0]
        self.assertEqual((taxa["inicio"], taxa["de"], taxa["leitura"]), ("R2", "4%", "melhorou"))
        self.assertIn("SPI", list(c["indicador"]))
        frases = canvas.frases_sintese(c)
        self.assertIn("SPI: 0,00 na R1 → 0,78 na R3", frases["melhorou"])
        self.assertEqual(frases["piorou"], [])

    def test_texto_do_time_ignora_instrucoes_e_arquivo_ausente(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sintese.md"
            self.assertEqual(canvas.texto_do_time(p), "")
            p.write_text("<!--\ninstruções\n-->\n", encoding="utf-8")
            self.assertEqual(canvas.texto_do_time(p), "")
            p.write_text("<!-- instruções -->\n\nO aceite das US atrasou.\n", encoding="utf-8")
            self.assertEqual(canvas.texto_do_time(p), "O aceite das US atrasou.")

    def test_arquivo_versionado_existe_e_as_instrucoes_nao_aparecem(self):
        self.assertTrue(canvas.SINTESE.exists())
        self.assertNotIn("<!--", canvas.texto_do_time())
