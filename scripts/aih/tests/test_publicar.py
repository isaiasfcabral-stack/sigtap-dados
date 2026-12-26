import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import publicar  # noqa: E402

ATUAL = {"sigtapCompetency": "202611", "sigtapPackage": "TabelaUnificada_202611_v2612231724.zip",
         "procedureCount": 5068, "databaseURL": "https://x/releases/download/aih-202611/reference.sqlite"}
CONTAGEM = {"procedimentos": 5068, "vinculos": 82472, "internacao": 3300, "estabelecimentos": 492201, "cids": 14400}


class Decisao(unittest.TestCase):
    def test_mesmo_pacote_nao_publica(self):
        self.assertEqual(publicar.decidir(ATUAL, "ftp://h/TabelaUnificada_202611_v2612231724.zip"), "igual")

    def test_mes_novo(self):
        self.assertEqual(publicar.decidir(ATUAL, "ftp://h/TabelaUnificada_202612_v2701101200.zip"), "nova")

    def test_mes_republicado(self):
        self.assertEqual(publicar.decidir(ATUAL, "ftp://h/TabelaUnificada_202611_v2612291200.zip"), "republicada")

    def test_nunca_volta_no_tempo(self):
        self.assertEqual(publicar.decidir(ATUAL, "ftp://h/TabelaUnificada_202610_v2712291200.zip"), "igual")
        self.assertEqual(publicar.decidir(ATUAL, "ftp://h/TabelaUnificada_202611_v2612010000.zip"), "igual")

    def test_nome_fora_do_padrao_e_erro(self):
        with self.assertRaises(ValueError):
            publicar.decidir(ATUAL, "ftp://h/outro.zip")

    def test_endereco_unico_por_pacote(self):
        a = publicar.etiqueta("TabelaUnificada_202611_v2612231724.zip")
        b = publicar.etiqueta("TabelaUnificada_202611_v2612291200.zip")
        self.assertEqual(a, "aih-202611-v2612231724")
        self.assertNotEqual(a, b)


class Conferencia(unittest.TestCase):
    def test_variacao_normal_passa(self):
        publicar.conferir(CONTAGEM, {**CONTAGEM, "procedimentos": 5100, "vinculos": 83000, "cids": 14410})

    def test_queda_grande_bloqueia(self):
        for campo in ("procedimentos", "vinculos", "internacao"):
            with self.subTest(campo), self.assertRaises(ValueError):
                publicar.conferir(CONTAGEM, {**CONTAGEM, campo: int(CONTAGEM[campo] * 0.85)})

    def test_hospitais_e_cids_nao_podem_sumir(self):
        for campo in ("estabelecimentos", "cids"):
            with self.subTest(campo), self.assertRaises(ValueError):
                publicar.conferir(CONTAGEM, {**CONTAGEM, campo: CONTAGEM[campo] - 1})


if __name__ == "__main__":
    unittest.main()
