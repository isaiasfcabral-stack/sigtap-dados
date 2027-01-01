#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Recorte da base SIGTAP para o LME Pronto: subgrupo 0604 (Componente Especializado), só com
quantidade máxima mensal e CIDs aceitos.

Uso: python3 scripts/lme_base.py dados/sigtap_data_AAAAMM.json lme/base.json

O app confere o arquivo antes de usar (competência, códigos, CIDs) e não inclui medicamento novo por aqui:
a classificação da receita é conferida a cada versão do app.
"""
import json, os, re, sys


def montar(itens):
    meds = [i for i in itens if i["codigo"].startswith("0604")]
    comps = {i["dtCompetencia"] for i in meds}
    if len(meds) < 300 or len(comps) != 1:
        raise SystemExit("ERRO: base LME suspeita (%d medicamentos, competências %s)" % (len(meds), sorted(comps)))
    saida, cids = {}, {}
    for i in meds:
        codigos = [c["code"] for c in i["cid"]]
        if not codigos:  # sem CID não há como emitir o LME
            continue
        for c in i["cid"]:
            if not re.match(r"^[A-Z]\d{2}[0-9X]?$", c["code"]):
                raise SystemExit("ERRO: CID inesperado %r em %s" % (c["code"], i["codigo"]))
            cids[c["code"]] = c["name"]
        saida[i["codigo"]] = [i["qtMaxExecucao"] or None, codigos]
    return {"v": 1, "competencia": comps.pop(), "itens": saida, "cids": cids}


def main(origem, destino):
    base = montar(json.load(open(origem, encoding="utf-8")))
    os.makedirs(os.path.dirname(destino) or ".", exist_ok=True)
    with open(destino, "w", encoding="utf-8") as f:
        json.dump(base, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    print("LME %s: %d medicamentos, %d CIDs" % (base["competencia"], len(base["itens"]), len(base["cids"])))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
