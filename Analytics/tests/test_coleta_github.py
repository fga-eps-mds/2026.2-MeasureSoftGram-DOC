"""Testes de scripts/coleta_github.py: execuções de CI buscadas por janelas (teto de 1000 da API), sem rede."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import coleta_github as cg  # noqa: E402

AGORA = datetime(2026, 9, 7, tzinfo=timezone.utc)


def _data(texto):
    return datetime.strptime(texto, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


class Resp:
    def __init__(self, status, corpo):
        self.status_code, self._corpo = status, corpo

    def json(self):
        return self._corpo

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class ApiFalsa:
    """actions/runs com o filtro ``created=ini..fim``; como a API real, só devolve as 1000 primeiras."""

    def __init__(self, criadas: list[datetime], status=200):
        self.criadas, self.status, self.buscas = criadas, status, []

    def get(self, url, params=None, timeout=None):
        a, b = (_data(x) for x in params["created"].split(".."))
        dentro = [i for i, c in enumerate(self.criadas) if a <= c <= b]
        self.buscas.append((a, b, params["page"]))
        ini = (params["page"] - 1) * 100
        visiveis = dentro[:cg.LIMITE_BUSCA]
        lote = [{"id": i, "created_at": self.criadas[i].strftime("%Y-%m-%dT%H:%M:%SZ"), "name": "CI"}
                for i in visiveis[ini:ini + 100]]
        return Resp(self.status, {"total_count": len(dentro), "workflow_runs": lote})


class JanelasTest(unittest.TestCase):
    def test_cobre_o_periodo_sem_buraco(self):
        js = cg.janelas(datetime(2026, 8, 24, tzinfo=timezone.utc), datetime(2026, 9, 10, tzinfo=timezone.utc))
        self.assertEqual(js[0][0], datetime(2026, 8, 24, tzinfo=timezone.utc))
        self.assertEqual(js[-1][1], datetime(2026, 9, 10, tzinfo=timezone.utc))
        self.assertTrue(all(b == c for (_, b), (c, _) in zip(js, js[1:])))


class ColetarRepoTest(unittest.TestCase):
    def test_passa_do_teto_de_1000_dividindo_a_janela(self):
        # 2500 execuções na mesma semana: a busca única pararia em 1000
        ini = datetime(2026, 8, 31, tzinfo=timezone.utc)
        criadas = [datetime.fromtimestamp(ini.timestamp() + i * 200, tz=timezone.utc) for i in range(2500)]
        r = cg.coletar_repo(ApiFalsa(criadas), "Repo", "2026-08-24", agora=AGORA, log=lambda *_: None)
        self.assertEqual(len(r["workflow_runs"]), 2500)
        self.assertEqual(r["total_count"], 2500)
        self.assertNotIn("avisos", r)
        datas = [x["created_at"] for x in r["workflow_runs"]]
        self.assertEqual(datas, sorted(datas, reverse=True))           # mais nova primeiro, como a API

    def test_janela_minima_cheia_fica_com_aviso(self):
        criadas = [datetime(2026, 9, 1, 10, tzinfo=timezone.utc)] * 1200      # 1200 no mesmo segundo
        avisos = []
        r = cg.coletar_repo(ApiFalsa(criadas), "Repo", "2026-08-24", agora=AGORA, log=avisos.append)
        self.assertEqual(len(r["workflow_runs"]), 1000)
        self.assertEqual(len(r["avisos"]), 1)
        self.assertTrue(any("teto da API" in a for a in avisos))

    def test_repositorio_sem_actions(self):
        r = cg.coletar_repo(ApiFalsa([], status=404), "Repo", "2026-08-24", agora=AGORA, log=lambda *_: None)
        self.assertEqual(r, {"erro": "repositório não encontrado ou sem Actions"})


if __name__ == "__main__":
    unittest.main()
