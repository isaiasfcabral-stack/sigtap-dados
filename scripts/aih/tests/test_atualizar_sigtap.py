import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from atualizar_sigtap import atualizar  # noqa: E402

LAYOUTS = {
    "tb_procedimento": [("CO_PROCEDIMENTO", 10), ("NO_PROCEDIMENTO", 40), ("DT_COMPETENCIA", 6)],
    "tb_modalidade": [("CO_MODALIDADE", 2), ("NO_MODALIDADE", 20)],
    "tb_cid": [("CO_CID", 4), ("NO_CID", 40)],
    "rl_procedimento_registro": [("CO_PROCEDIMENTO", 10), ("CO_REGISTRO", 2)],
    "rl_procedimento_modalidade": [("CO_PROCEDIMENTO", 10), ("CO_MODALIDADE", 2)],
    "rl_procedimento_cid": [("CO_PROCEDIMENTO", 10), ("CO_CID", 4)],
}


def pacote(caminho, competencia="202611"):
    linhas = {
        "tb_procedimento": [("0407040161", "LAPAROTOMIA EXPLORADORA", competencia), ("0403010020", "CRANIOTOMIA", competencia)],
        "tb_modalidade": [("02", "Hospitalar")],
        "tb_cid": [("C719", "Encéfalo, não especificado"), ("U999", "CID novo")],
        "rl_procedimento_registro": [("0407040161", "03"), ("0403010020", "03"), ("0403010020", "05")],
        "rl_procedimento_modalidade": [("0407040161", "02"), ("0403010020", "02")],
        "rl_procedimento_cid": [("0403010020", "C719"), ("0403010020", "U999")],
    }
    with zipfile.ZipFile(caminho, "w") as z:
        for nome, colunas in LAYOUTS.items():
            texto, inicio = "Coluna,Tamanho,Inicio,Fim,Tipo\r\n", 1
            for coluna, tamanho in colunas:
                texto += f"{coluna},{tamanho},{inicio},{inicio + tamanho - 1},CHAR\r\n"
                inicio += tamanho
            z.writestr(f"{nome}_layout.txt", texto)
            corpo = "".join("".join(v.ljust(t) for v, (_, t) in zip(l, colunas)) + "\r\n" for l in linhas[nome])
            z.writestr(f"{nome}.txt", corpo.encode("iso-8859-1"))


class AtualizarSigtapTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.raiz = Path(self.pasta.name)
        self.base = self.raiz / "base.sqlite"
        with sqlite3.connect(self.base) as banco:
            banco.executescript((RAIZ / "schema.sql").read_text(encoding="utf-8"))
            banco.execute("INSERT INTO establishment VALUES ('0000019','HOSPITAL A','HOSPITAL A','SP','355030','SAO PAULO','05',1)")
            banco.execute("INSERT INTO cid VALUES ('C71.9','Nome da CID-10 oficial','NOME')")
            banco.execute("INSERT INTO procedure VALUES ('0000000000','EXTINTO','AIH-P','Hospitalar','202606')")
            banco.execute("INSERT INTO procedure_cid VALUES ('0000000000','C71.9')")
            banco.executemany("INSERT INTO metadata VALUES (?,?)", [("cnes_version", "2026-08-01"), ("cid_version", "V2007"), ("sigtap_competency", "202606")])
        self.zip = self.raiz / "TabelaUnificada_202611.zip"
        pacote(self.zip)
        self.saida = self.raiz / "nova.sqlite"

    def consulta(self, sql):
        banco = sqlite3.connect(self.saida)
        try:
            return banco.execute(sql).fetchall()
        finally:
            banco.close()

    def test_troca_procedimentos_e_mantem_o_resto(self):
        atualizar(self.base, self.zip, self.saida, minimo=1)
        self.assertEqual(self.consulta("SELECT code, registration, competency FROM procedure ORDER BY code"), [
            ("0403010020", "AIH-P / AIH-S", "202611"), ("0407040161", "AIH-P", "202611")])
        self.assertEqual(self.consulta("SELECT cid_code FROM procedure_cid ORDER BY 1"), [("C71.9",), ("U99.9",)])
        self.assertEqual(self.consulta("SELECT name FROM cid WHERE code='C71.9'"), [("Nome da CID-10 oficial",)])
        self.assertEqual(self.consulta("SELECT count(*) FROM establishment"), [(1,)])
        self.assertEqual(dict(self.consulta("SELECT * FROM metadata"))["sigtap_competency"], "202611")
        self.assertEqual(self.consulta("SELECT p.code FROM procedure_fts f JOIN procedure p ON p.rowid=f.rowid WHERE procedure_fts MATCH 'laparotomia'"), [("0407040161",)])

    def test_pacote_incompleto_nao_troca_a_base(self):
        with self.assertRaises(ValueError):
            atualizar(self.base, self.zip, self.saida)
        self.assertFalse(self.saida.exists())

    def test_manifesto_traz_data_legivel_pelo_app(self):
        atualizar(self.base, self.zip, self.saida, minimo=1)
        subprocess.run([sys.executable, str(RAIZ / "package_update.py"), "--database", str(self.saida), "--output", str(self.raiz / "pub"), "--database-url", "https://exemplo.org/r.sqlite"], check=True)
        manifesto = json.loads((self.raiz / "pub/manifest.json").read_text())
        self.assertRegex(manifesto["generatedAt"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(len(manifesto["sigtapSHA256"]), 64)


if __name__ == "__main__":
    unittest.main()
