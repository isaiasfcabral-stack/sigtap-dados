#!/usr/bin/env python3
"""Build the offline AIH Fácil public-reference SQLite database."""

import argparse
import csv
import hashlib
import io
import json
import os
import sqlite3
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path


SCHEMA_VERSION = 1
CHUNK_SIZE = 1024 * 1024


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalized_text(value):
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join(
        "".join(char for char in decomposed if not unicodedata.combining(char)).upper().split()
    )


def compact_cid(value):
    return "".join(char for char in str(value or "").upper() if char.isalnum())


def formatted_cid(value):
    compact = compact_cid(value)
    return compact if len(compact) <= 3 else compact[:3] + "." + compact[3:]


def parse_cid_xml(raw):
    raw = raw.replace(b"&cruz;", "†".encode("iso-8859-1", errors="xmlcharrefreplace"))
    raw = raw.replace(b"&aster;", b"*")
    return ET.fromstring(raw)


def iter_json_array(binary_stream):
    """Yield values from a top-level JSON array without loading the file."""
    decoder = json.JSONDecoder()
    text = ""
    position = 0
    started = False
    finished = False

    while not finished:
        chunk = binary_stream.read(CHUNK_SIZE)
        if chunk:
            text += chunk.decode("utf-8")

        while True:
            while position < len(text) and text[position].isspace():
                position += 1
            if not started:
                if position >= len(text):
                    break
                if text[position] != "[":
                    raise ValueError("O JSON CNES deve conter uma lista na raiz.")
                started = True
                position += 1
                continue

            while position < len(text) and (text[position].isspace() or text[position] == ","):
                position += 1
            if position < len(text) and text[position] == "]":
                finished = True
                position += 1
                break
            if position >= len(text):
                break

            try:
                value, end = decoder.raw_decode(text, position)
            except json.JSONDecodeError:
                break
            yield value
            position = end

        if position:
            text = text[position:]
            position = 0
        if not chunk:
            if not finished:
                raise ValueError("JSON CNES incompleto.")
            break


def nested_uf(value):
    if isinstance(value, dict):
        sigla = value.get("sigla")
        if isinstance(sigla, str) and len(sigla) == 2:
            return sigla.upper()
        for nested in value.values():
            result = nested_uf(nested)
            if result:
                return result
    elif isinstance(value, list):
        for nested in value:
            result = nested_uf(nested)
            if result:
                return result
    return ""


def load_municipalities(path):
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    municipalities = {}
    for row in rows:
        full_code = str(row.get("id", ""))
        six_digit_code = full_code[:6]
        record = (str(row.get("nome", "")), nested_uf(row))
        if full_code:
            municipalities[full_code] = record
        if six_digit_code:
            municipalities[six_digit_code] = record
    return municipalities


def cid_rows(cid_zip):
    with zipfile.ZipFile(cid_zip) as archive:
        names = [name for name in archive.namelist() if name.upper().endswith(".CSV")]
        preferred = [
            name for name in names
            if Path(name).name.upper() in {"CATEG.CSV", "SUBCATEG.CSV"}
        ]
        for name in preferred:
            raw = archive.read(name).decode("iso-8859-1", errors="replace")
            reader = csv.DictReader(io.StringIO(raw), delimiter=";")
            for row in reader:
                normalized = {
                    str(key).strip().upper(): str(value or "").strip()
                    for key, value in row.items()
                    if key is not None and not isinstance(value, list)
                }
                code = normalized.get("SUBCAT") or normalized.get("CAT") or normalized.get("CODIGO") or normalized.get("CODE")
                title = normalized.get("DESCRICAO") or normalized.get("DESCRABREV") or normalized.get("NAME")
                if code and title:
                    yield formatted_cid(code), title
        if preferred:
            return

        xml_name = next(
            (name for name in archive.namelist() if Path(name).name.upper() == "CID10.XML"),
            None,
        )
        if xml_name is None:
            raise ValueError("O pacote CID deve conter os CSV oficiais ou CID10.xml.")
        root = parse_cid_xml(archive.read(xml_name))
        for category in root.iter("categoria"):
            category_name = category.findtext("nome", default="").strip()
            category_code = formatted_cid(category.attrib.get("codcat", ""))
            if category_code and category_name:
                yield category_code, category_name
            for subcategory in category.findall("subcategoria"):
                code = formatted_cid(subcategory.attrib.get("codsubcat", ""))
                title = subcategory.findtext("nome", default="").strip()
                if code and title:
                    yield code, title


def cid_version(cid_zip):
    with zipfile.ZipFile(cid_zip) as archive:
        xml_name = next(
            (name for name in archive.namelist() if Path(name).name.upper() == "CID10.XML"),
            None,
        )
        if xml_name:
            root = parse_cid_xml(archive.read(xml_name))
            return root.attrib.get("versao", "desconhecida")
    return "2008"


def cnes_version(cnes_zip):
    with zipfile.ZipFile(cnes_zip) as archive:
        info = archive.getinfo(next(name for name in archive.namelist() if name.lower().endswith(".json")))
        year, month, day = info.date_time[:3]
        return f"{year:04d}-{month:02d}-{day:02d}"


def insert_establishments(database, cnes_zip, municipalities):
    count = 0
    with zipfile.ZipFile(cnes_zip) as archive:
        json_name = next(name for name in archive.namelist() if name.lower().endswith(".json"))
        with archive.open(json_name) as source:
            batch = []
            for row in iter_json_array(source):
                if str(row.get("CO_MOTIVO_DESAB", "")).strip():
                    continue
                cnes = str(row.get("CO_CNES", "")).strip().zfill(7)
                if not cnes.isdigit() or len(cnes) != 7:
                    continue
                municipality_code = str(row.get("CO_IBGE", "")).strip()
                municipality_name, uf_from_ibge = municipalities.get(municipality_code, ("", ""))
                uf = uf_from_ibge or str(row.get("CO_UF", "")).strip()
                hospital_value = str(row.get("ST_ATEND_HOSPITALAR", "")).strip().lower()
                hospital_care = int(hospital_value in {"1", "1.0", "sim", "true"})
                batch.append((
                    cnes,
                    str(row.get("NO_FANTASIA", "")).strip(),
                    str(row.get("NO_RAZAO_SOCIAL", "")).strip(),
                    uf,
                    municipality_code,
                    municipality_name,
                    str(row.get("TP_UNIDADE", "")).strip(),
                    hospital_care,
                ))
                if len(batch) >= 5000:
                    database.executemany(
                        "INSERT OR REPLACE INTO establishment VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        batch,
                    )
                    count += len(batch)
                    batch.clear()
            if batch:
                database.executemany(
                    "INSERT OR REPLACE INTO establishment VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    batch,
                )
                count += len(batch)
    return count


def insert_cids(database, source_zip):
    rows = [(code, name, normalized_text(name)) for code, name in cid_rows(source_zip)]
    database.executemany("INSERT OR REPLACE INTO cid VALUES (?, ?, ?)", rows)
    return len(rows)


def insert_procedures(database, sigtap_json):
    procedures = json.loads(Path(sigtap_json).read_text(encoding="utf-8"))
    if isinstance(procedures, dict):
        procedures = procedures.get("procedimentos") or procedures.get("procedures") or []

    procedure_rows = []
    relationship_rows = []
    missing_cids = {}
    for row in procedures:
        code = str(row.get("codigo") or row.get("code") or "").strip()
        if not code:
            continue
        procedure_rows.append((
            code,
            str(row.get("nome") or row.get("name") or "").strip(),
            str(row.get("registro") or row.get("registration") or "").strip(),
            str(row.get("modalidade") or row.get("modality") or "").strip(),
            str(row.get("dtCompetencia") or row.get("competencia") or row.get("competency") or "").strip(),
        ))
        for cid in row.get("cid") or row.get("cids") or []:
            if isinstance(cid, str):
                cid_code, cid_name = formatted_cid(cid), ""
            else:
                cid_code = formatted_cid(cid.get("code") or cid.get("codigo") or "")
                cid_name = str(cid.get("name") or cid.get("nome") or "").strip()
            if cid_code:
                relationship_rows.append((code, cid_code))
                missing_cids.setdefault(cid_code, cid_name or cid_code)

    database.executemany("INSERT OR REPLACE INTO procedure VALUES (?, ?, ?, ?, ?)", procedure_rows)
    database.executemany(
        "INSERT OR IGNORE INTO cid VALUES (?, ?, ?)",
        [(code, name, normalized_text(name)) for code, name in missing_cids.items()],
    )
    database.executemany("INSERT OR IGNORE INTO procedure_cid VALUES (?, ?)", relationship_rows)
    return len(procedure_rows), len(set(relationship_rows))


def build_database(cnes_zip, municipalities_json, cid_zip, sigtap_json, output):
    cnes_zip = Path(cnes_zip)
    municipalities_json = Path(municipalities_json)
    cid_zip = Path(cid_zip)
    sigtap_json = Path(sigtap_json)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".building")
    if temporary.exists():
        temporary.unlink()

    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    database = sqlite3.connect(temporary)
    try:
        database.executescript(schema)
        municipalities = load_municipalities(municipalities_json)
        establishment_count = insert_establishments(database, cnes_zip, municipalities)
        cid_count = insert_cids(database, cid_zip)
        procedure_count, relationship_count = insert_procedures(database, sigtap_json)
        database.execute("INSERT INTO establishment_fts(establishment_fts) VALUES('rebuild')")
        database.execute("INSERT INTO cid_fts(cid_fts) VALUES('rebuild')")
        database.execute("INSERT INTO procedure_fts(procedure_fts) VALUES('rebuild')")

        competency_row = database.execute("SELECT MAX(competency) FROM procedure").fetchone()
        metadata = {
            "schema_version": str(SCHEMA_VERSION),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "cnes_source": "https://dadosabertos.saude.gov.br/dataset/cnes-cadastro-nacional-de-estabelecimentos-de-saude/resource/cd884664-b378-4c6c-854b-6a08faa25d19",
            "cnes_sha256": sha256_file(cnes_zip),
            "municipalities_source": "https://servicodados.ibge.gov.br/api/v1/localidades/municipios",
            "municipalities_sha256": sha256_file(municipalities_json),
            "cnes_version": cnes_version(cnes_zip),
            "cid_source": "https://www2.datasus.gov.br/cid10/V2008/download.htm",
            "cid_version": cid_version(cid_zip),
            "cid_sha256": sha256_file(cid_zip),
            "sigtap_sha256": sha256_file(sigtap_json),
            "sigtap_competency": str(competency_row[0] or ""),
            "establishment_count": str(establishment_count),
            "cid_count": str(cid_count),
            "procedure_count": str(procedure_count),
            "procedure_cid_count": str(relationship_count),
        }
        database.executemany("INSERT INTO metadata VALUES (?, ?)", sorted(metadata.items()))
        integrity = database.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError("Falha de integridade no banco gerado: " + integrity)
        database.commit()
        database.execute("VACUUM")
    except Exception:
        database.close()
        if temporary.exists():
            temporary.unlink()
        raise
    else:
        database.close()
        os.replace(temporary, output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cnes", required=True, type=Path)
    parser.add_argument("--municipalities", required=True, type=Path)
    parser.add_argument("--cid", required=True, type=Path)
    parser.add_argument("--sigtap", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    arguments = parser.parse_args()
    build_database(
        cnes_zip=arguments.cnes,
        municipalities_json=arguments.municipalities,
        cid_zip=arguments.cid,
        sigtap_json=arguments.sigtap,
        output=arguments.output,
    )


if __name__ == "__main__":
    main()
