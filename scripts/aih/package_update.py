#!/usr/bin/env python3
"""Create a deterministic public-reference update manifest."""

import argparse
import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def generated_at(value):
    """Data da base em ISO 8601 sem frações: o app não lê frações de segundo no manifesto."""
    moment = datetime.fromisoformat(value).astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--database-url", required=True)
    arguments = parser.parse_args()
    if not arguments.database_url.startswith("https://"):
        parser.error("--database-url deve usar HTTPS.")

    arguments.output.mkdir(parents=True, exist_ok=True)
    packaged_database = arguments.output / "reference.sqlite"
    shutil.copy2(arguments.database, packaged_database)
    with sqlite3.connect(packaged_database) as database:
        metadata = dict(database.execute("SELECT key, value FROM metadata"))
        procedure_count = database.execute("SELECT COUNT(*) FROM procedure").fetchone()[0]
        schema_version = database.execute("PRAGMA user_version").fetchone()[0]
    digest = hashlib.sha256(packaged_database.read_bytes()).hexdigest()
    manifest = {
        "bytes": packaged_database.stat().st_size,
        "cidVersion": metadata.get("cid_version", ""),
        "cnesVersion": metadata.get("cnes_version", metadata.get("generated_at", "")),
        "databaseURL": arguments.database_url,
        "generatedAt": generated_at(metadata["generated_at"]),
        "procedureCount": procedure_count,
        "schemaVersion": schema_version,
        "sha256": digest,
        "sigtapCompetency": metadata.get("sigtap_competency", ""),
        "sigtapPackage": metadata.get("sigtap_package", ""),
        "sigtapSHA256": metadata.get("sigtap_sha256", ""),
    }
    (arguments.output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
