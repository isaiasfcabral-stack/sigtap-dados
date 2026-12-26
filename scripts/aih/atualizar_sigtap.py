#!/usr/bin/env python3
"""Troca só a parte SIGTAP da base pública, direto do pacote oficial do DATASUS.

CNES, municípios e CID-10 ficam como estão na base de entrada.

python3 DataPipeline/atualizar_sigtap.py \\
  --base AIHFacil/Resources/Databases/reference.sqlite \\
  --pacote TabelaUnificada_AAAAMM_vXXXXXXXXXX.zip \\
  --saida AIHFacil/Resources/Databases/reference.sqlite
"""

import argparse
import csv
import io
import os
import shutil
import sqlite3
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from build_reference_db import formatted_cid, normalized_text, sha256_file

REGISTROS = {
    "01": "BPA-C", "02": "BPA-I", "03": "AIH-P", "04": "AIH-E", "05": "AIH-S",
    "06": "APAC-P", "07": "APAC-S", "08": "RAAS-AD", "09": "RAAS-PS", "10": "e-SUS",
}
MINIMO_PROCEDIMENTOS = 4_000


def ler_tabela(pacote, nome):
    """Lê uma tabela de largura fixa conforme o layout que vem no próprio pacote."""
    layout = pacote.read(f"{nome}_layout.txt").decode("iso-8859-1")
    colunas = [
        (linha["Coluna"].strip(), int(linha["Inicio"]) - 1, int(linha["Fim"]))
        for linha in csv.DictReader(io.StringIO(layout))
    ]
    texto = pacote.read(f"{nome}.txt").decode("iso-8859-1")
    for linha in texto.split("\n"):
        if linha.strip():
            linha = linha.rstrip("\r")
            yield {coluna: linha[inicio:fim].strip() for coluna, inicio, fim in colunas}


def ler_sigtap(caminho):
    with zipfile.ZipFile(caminho) as pacote:
        modalidades = {l["CO_MODALIDADE"]: l["NO_MODALIDADE"] for l in ler_tabela(pacote, "tb_modalidade")}
        registros, modos = defaultdict(set), defaultdict(set)
        for linha in ler_tabela(pacote, "rl_procedimento_registro"):
            registros[linha["CO_PROCEDIMENTO"]].add(linha["CO_REGISTRO"])
        for linha in ler_tabela(pacote, "rl_procedimento_modalidade"):
            modos[linha["CO_PROCEDIMENTO"]].add(linha["CO_MODALIDADE"])
        desconhecidos = {c for grupo in registros.values() for c in grupo} - REGISTROS.keys()
        if desconhecidos:
            raise ValueError(f"Instrumento de registro desconhecido: {sorted(desconhecidos)}")
        procedimentos = [
            (
                linha["CO_PROCEDIMENTO"],
                " ".join(linha["NO_PROCEDIMENTO"].split()),
                " / ".join(REGISTROS[c] for c in sorted(registros[linha["CO_PROCEDIMENTO"]])),
                " / ".join(modalidades.get(c, c) for c in sorted(modos[linha["CO_PROCEDIMENTO"]])),
                linha["DT_COMPETENCIA"],
            )
            for linha in ler_tabela(pacote, "tb_procedimento")
        ]
        nomes_cid = {formatted_cid(l["CO_CID"]): l["NO_CID"] for l in ler_tabela(pacote, "tb_cid")}
        vinculos = {
            (linha["CO_PROCEDIMENTO"], formatted_cid(linha["CO_CID"]))
            for linha in ler_tabela(pacote, "rl_procedimento_cid")
        }
    return procedimentos, vinculos, nomes_cid


def atualizar(base, pacote, saida, minimo=MINIMO_PROCEDIMENTOS):
    base, pacote, saida = Path(base), Path(pacote), Path(saida)
    procedimentos, vinculos, nomes_cid = ler_sigtap(pacote)
    if len(procedimentos) < minimo:
        raise ValueError(f"Pacote incompleto: {len(procedimentos)} procedimentos.")
    competencias = {p[4] for p in procedimentos}
    if len(competencias) != 1:
        raise ValueError(f"O pacote mistura competências: {sorted(competencias)}")
    codigos = {p[0] for p in procedimentos}
    orfaos = {v for v in vinculos if v[0] not in codigos}
    vinculos -= orfaos

    temporario = saida.with_suffix(saida.suffix + ".building")
    shutil.copyfile(base, temporario)
    banco = sqlite3.connect(temporario)
    try:
        banco.execute("PRAGMA foreign_keys = ON")
        banco.execute("DELETE FROM procedure_cid")
        banco.execute("DELETE FROM procedure")
        banco.executemany("INSERT INTO procedure VALUES (?, ?, ?, ?, ?)", procedimentos)
        banco.executemany(
            "INSERT OR IGNORE INTO cid VALUES (?, ?, ?)",
            [(c, nomes_cid.get(c, c), normalized_text(nomes_cid.get(c, c))) for _, c in sorted(vinculos)],
        )
        banco.executemany("INSERT INTO procedure_cid VALUES (?, ?)", sorted(vinculos))
        metadados = {
            "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "sigtap_competency": competencias.pop(),
            "sigtap_package": pacote.name,
            "sigtap_sha256": sha256_file(pacote),
            "procedure_count": str(len(procedimentos)),
            "procedure_cid_count": str(len(vinculos)),
            "cid_count": str(banco.execute("SELECT COUNT(*) FROM cid").fetchone()[0]),
        }
        banco.executemany("INSERT OR REPLACE INTO metadata VALUES (?, ?)", sorted(metadados.items()))
        banco.commit()
        # VACUUM pode renumerar as linhas, e os índices apontam para esses números: indexar depois.
        banco.execute("VACUUM")
        for tabela in ("procedure_fts", "cid_fts", "establishment_fts"):
            banco.execute(f"INSERT INTO {tabela}({tabela}) VALUES('rebuild')")
            banco.execute(f"INSERT INTO {tabela}({tabela}, rank) VALUES('integrity-check', 1)")
        banco.commit()
        if banco.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Falha de integridade no banco gerado.")
        if banco.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Vínculo sem procedimento ou CID correspondente.")
    except Exception:
        banco.close()
        temporario.unlink(missing_ok=True)
        raise
    banco.close()
    os.replace(temporario, saida)
    return metadados


if __name__ == "__main__":
    analisador = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for nome in ("--base", "--pacote", "--saida"):
        analisador.add_argument(nome, required=True, type=Path)
    argumentos = analisador.parse_args()
    for chave, valor in atualizar(argumentos.base, argumentos.pacote, argumentos.saida).items():
        print(f"{chave}: {valor}")
