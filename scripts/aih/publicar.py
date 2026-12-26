#!/usr/bin/env python3
"""Mantém a base do AIH Fácil em dia com o DATASUS.

python3 scripts/aih/publicar.py            confere, gera e publica se houver pacote novo
python3 scripts/aih/publicar.py --ensaio   gera e confere com o pacote atual, sem publicar

Só a parte SIGTAP muda. Hospitais (CNES), municípios e CID-10 vêm da base já publicada.
O manifesto só é trocado depois que o arquivo novo foi baixado de volta e conferido.
Não mexe em nada do app SIGTAP (manifest.json, dados/ e deltas/).
"""

import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
sys.path[:0] = [str(AQUI), str(AQUI.parent)]
from atualizar import DatasusIndisponivel, descobrir, http_get  # noqa: E402
from atualizar_sigtap import atualizar  # noqa: E402
from build_reference_db import sha256_file  # noqa: E402

REPOSITORIO = "isaiasfcabral-stack/sigtap-dados"
MANIFESTO = RAIZ / "aih" / "manifest.json"
PACOTE = re.compile(r"TabelaUnificada_(\d{6})_v(\d+)\.zip$")
QUEDA_MAXIMA = 0.10


def versao(nome):
    achado = PACOTE.search(nome or "")
    if not achado:
        raise ValueError(f"Nome de pacote fora do padrão: {nome}")
    return achado.groups()


def decidir(manifesto, url):
    nova, atual = versao(url), versao(manifesto["sigtapPackage"])
    if nova[0] > atual[0]:
        return "nova"
    if nova[0] == atual[0] and nova[1] > atual[1]:
        return "republicada"
    return "igual"


def etiqueta(nome):
    """Endereço próprio por pacote: quem está baixando a base anterior não é interrompido."""
    return "aih-%s-v%s" % versao(nome)


def contar(base):
    banco = sqlite3.connect(base)
    try:
        def um(sql):
            return banco.execute(sql).fetchone()[0]
        return {
            "procedimentos": um("SELECT COUNT(*) FROM procedure"),
            "vinculos": um("SELECT COUNT(*) FROM procedure_cid"),
            "internacao": um("SELECT COUNT(*) FROM procedure WHERE registration LIKE '%AIH-%'"),
            "estabelecimentos": um("SELECT COUNT(*) FROM establishment"),
            "cids": um("SELECT COUNT(*) FROM cid"),
        }
    finally:
        banco.close()


def conferir(antes, depois):
    for campo in ("procedimentos", "vinculos", "internacao"):
        if depois[campo] < antes[campo] * (1 - QUEDA_MAXIMA):
            raise ValueError(f"Queda anormal em {campo}: {antes[campo]} -> {depois[campo]}")
    if depois["estabelecimentos"] != antes["estabelecimentos"]:
        raise ValueError("A lista de hospitais mudou, e esta rotina não deveria mexer nela.")
    if depois["cids"] < antes["cids"]:
        raise ValueError("Sumiram códigos da CID-10.")


def baixar(url, destino):
    with urllib.request.urlopen(url, timeout=300) as origem, open(destino, "wb") as saida:
        shutil.copyfileobj(origem, saida)
    return destino


def rodar(*comando):
    subprocess.run(comando, check=True, cwd=RAIZ)


def publicar(base, manifesto_novo, tag, contagem):
    novo = json.loads(manifesto_novo.read_text(encoding="utf-8"))
    existe = subprocess.run(["gh", "release", "view", tag, "-R", REPOSITORIO], capture_output=True).returncode == 0
    if not existe:
        comp = novo["sigtapCompetency"]
        rodar("gh", "release", "create", tag, "-R", REPOSITORIO, "--latest=false",
              "--title", f"Base do AIH Fácil: SIGTAP {comp[4:]}/{comp[:4]}",
              "--notes", f"Base de consulta do app AIH Fácil: SIGTAP {comp}, CNES {novo['cnesVersion']}, "
                         f"CID-10 {novo['cidVersion']}. {contagem['procedimentos']} procedimentos e "
                         f"{contagem['vinculos']} vínculos com CID. Dados públicos do DATASUS, do Ministério da "
                         f"Saúde e do IBGE. Projeto independente, sem vínculo com esses órgãos.\n\nSHA-256: {novo['sha256']}")
    # Só há arquivo aqui se uma execução anterior parou antes de trocar o manifesto.
    rodar("gh", "release", "upload", tag, str(base), "-R", REPOSITORIO, "--clobber")
    volta = baixar(novo["databaseURL"], base.with_name("volta.sqlite"))
    if sha256_file(volta) != novo["sha256"]:
        raise RuntimeError("O arquivo publicado não confere; o manifesto não foi trocado.")
    shutil.copyfile(manifesto_novo, MANIFESTO)


def main():
    ensaio = "--ensaio" in sys.argv
    manifesto = json.loads(MANIFESTO.read_text(encoding="utf-8"))
    _, url = descobrir()
    nome = url.rsplit("/", 1)[-1]
    caso = decidir(manifesto, url)
    print(f"{caso}: DATASUS {nome}, publicado {manifesto['sigtapPackage']}")
    if caso == "igual" and not ensaio:
        return
    with tempfile.TemporaryDirectory() as temporaria:
        pasta = Path(temporaria)
        base = baixar(manifesto["databaseURL"], pasta / "atual.sqlite")
        if sha256_file(base) != manifesto["sha256"]:
            raise RuntimeError("A base publicada hoje não confere com o manifesto.")
        pacote = pasta / nome
        pacote.write_bytes(http_get(url))
        nova = pasta / "nova.sqlite"
        atualizar(base, pacote, nova)
        antes, depois = contar(base), contar(nova)
        for campo in antes:
            print(f"  {campo}: {antes[campo]} -> {depois[campo]}")
        conferir(antes, depois)
        tag = etiqueta(nome)
        rodar(sys.executable, str(AQUI / "package_update.py"), "--database", str(nova), "--output", str(pasta / "pub"),
              "--database-url", f"https://github.com/{REPOSITORIO}/releases/download/{tag}/reference.sqlite")
        if ensaio:
            print("ensaio: nada foi publicado")
            print((pasta / "pub/manifest.json").read_text(encoding="utf-8"))
            return
        publicar(pasta / "pub/reference.sqlite", pasta / "pub/manifest.json", tag, depois)
        print(f"publicado: {tag}")


if __name__ == "__main__":
    try:
        main()
    except DatasusIndisponivel as erro:
        sys.exit(f"ERRO: não deu para verificar o DATASUS: {erro}")
