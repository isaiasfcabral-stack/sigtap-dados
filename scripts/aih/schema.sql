PRAGMA foreign_keys = ON;
PRAGMA user_version = 1;

CREATE TABLE metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE establishment (
    cnes TEXT PRIMARY KEY,
    fantasy_name TEXT NOT NULL,
    legal_name TEXT NOT NULL,
    uf TEXT NOT NULL,
    municipality_code TEXT NOT NULL,
    municipality_name TEXT NOT NULL,
    unit_type TEXT NOT NULL,
    hospital_care INTEGER NOT NULL CHECK(hospital_care IN (0, 1))
);

CREATE INDEX establishment_location_idx
    ON establishment(uf, municipality_code);

CREATE VIRTUAL TABLE establishment_fts USING fts5(
    cnes,
    fantasy_name,
    legal_name,
    municipality_name,
    content='establishment',
    content_rowid='rowid',
    detail='none',
    columnsize=0,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE cid (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL
);

CREATE VIRTUAL TABLE cid_fts USING fts5(
    code,
    name,
    content='cid',
    content_rowid='rowid',
    detail='none',
    columnsize=0,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE procedure (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    registration TEXT NOT NULL,
    modality TEXT NOT NULL,
    competency TEXT NOT NULL
);

CREATE VIRTUAL TABLE procedure_fts USING fts5(
    code,
    name,
    content='procedure',
    content_rowid='rowid',
    detail='none',
    columnsize=0,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE procedure_cid (
    procedure_code TEXT NOT NULL REFERENCES procedure(code),
    cid_code TEXT NOT NULL REFERENCES cid(code),
    PRIMARY KEY(procedure_code, cid_code)
);

CREATE INDEX procedure_cid_cid_idx ON procedure_cid(cid_code, procedure_code);
