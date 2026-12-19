"""Disposable SQLite FTS index, with explicit ACL and all-version retrieval."""

from __future__ import annotations

import os
import re
import sqlite3
import tempfile
from pathlib import Path

from .store import extract, object_path, records, verify

TOKEN = re.compile(r"\w+", re.UNICODE)


def chunks(content: str, maximum: int = 1100) -> list[tuple[str, str]]:
    section = "Document"
    pending: list[str] = []
    out: list[tuple[str, str]] = []

    def flush() -> None:
        if pending:
            combined = "\n".join(pending).strip()
            for start in range(0, len(combined), maximum):
                fragment = combined[start : start + maximum].strip()
                if fragment:
                    out.append((section, fragment))
            pending.clear()

    for line in content.splitlines():
        if line.lstrip().startswith("# ") or line.lstrip().startswith("## ") or line.lstrip().startswith("### "):
            flush()
            section = line.lstrip("# ").strip() or "Document"
        else:
            pending.append(line)
    flush()
    return out


def db_path(home: Path) -> Path:
    return home / "index.sqlite3"


def rebuild(home: Path) -> dict:
    snapshot = records(home)
    inspection = verify(home, snapshot=snapshot)
    if inspection["broken_blobs"]:
        raise ValueError("Source integrity check failed: " + ", ".join(inspection["broken_blobs"]))
    if not home.is_dir():
        raise ValueError("Run init or import a document first")
    with tempfile.NamedTemporaryFile(dir=home, prefix="index.building.", suffix=".sqlite3", delete=False) as tmp:
        temp_db = Path(tmp.name)
    conn = None
    try:
        conn = sqlite3.connect(temp_db)
        conn.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE docs (
                record_id TEXT PRIMARY KEY,
                family_id TEXT NOT NULL,
                version TEXT NOT NULL,
                title TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                source_system TEXT NOT NULL,
                source_updated_at TEXT,
                occurred_at TEXT,
                ingested_at TEXT NOT NULL,
                origin_id TEXT NOT NULL
            );
            CREATE TABLE doc_acl (
                record_id TEXT NOT NULL REFERENCES docs(record_id),
                group_name TEXT NOT NULL,
                PRIMARY KEY (record_id, group_name)
            );
            CREATE TABLE passages (
                id INTEGER PRIMARY KEY,
                record_id TEXT NOT NULL REFERENCES docs(record_id),
                section TEXT NOT NULL,
                content TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE passages_fts USING fts5(content, content='passages', content_rowid='id');
        """)
        passages_total = 0
        for r in snapshot:
            if r["ingest_status"] != "processed":
                continue
            raw = object_path(home, r["sha256"]).read_bytes()
            text = extract(raw, Path(r["title"]).suffix.lower())
            if text is None:
                raise ValueError("Extractor changed without a migration")
            conn.execute(
                "INSERT INTO docs VALUES (?,?,?,?,?,?,?,?,?,?)",
                (r["record_id"], r["family_id"], r["version"], r["title"], r["sha256"],
                 r["source_system"], r["source_updated_at"], r["occurred_at"], r["ingested_at"], r["origin_id"]),
            )
            for g in r["allowed_groups"]:
                conn.execute("INSERT INTO doc_acl VALUES (?,?)", (r["record_id"], g))
            for heading, piece in chunks(text):
                cur = conn.execute(
                    "INSERT INTO passages (record_id,section,content) VALUES (?,?,?)",
                    (r["record_id"], heading, piece),
                )
                conn.execute("INSERT INTO passages_fts (rowid,content) VALUES (?,?)", (cur.lastrowid, piece))
                passages_total += 1
        conn.commit()
        conn.close()
        conn = None
        os.replace(temp_db, db_path(home))
    finally:
        if conn is not None:
            conn.close()
        temp_db.unlink(missing_ok=True)
    return {**inspection, "indexed_passages": passages_total}


def _connection(home: Path) -> sqlite3.Connection:
    if not db_path(home).is_file():
        raise ValueError("No index found: run index first")
    conn = sqlite3.connect(db_path(home).absolute().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _groups(groups: tuple[str, ...]) -> list[str]:
    valid = sorted({g.strip() for g in groups if g.strip()})
    if not valid:
        raise ValueError("Access group required")
    return valid


def search(home: Path, query: str, *, groups: tuple[str, ...] = ("owner",), limit: int = 10) -> dict:
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    terms = TOKEN.findall(query.casefold())[:24]
    if not terms:
        return {"query": query, "matches": [], "note": "No search terms"}
    fts_query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
    allowed = _groups(groups)
    slots = ",".join("?" for _ in allowed)
    # ACL happens inside SQL, before ranking and limiting. Caller group is not authentication.
    sql = f"""
      SELECT d.record_id,d.family_id,d.version,d.title,d.sha256,d.source_system,
             d.source_updated_at,d.occurred_at,d.origin_id,
             p.section,p.content,bm25(passages_fts) AS relevance
      FROM passages_fts JOIN passages p ON p.id=passages_fts.rowid
      JOIN docs d ON d.record_id=p.record_id
      WHERE passages_fts MATCH ?
        AND EXISTS (SELECT 1 FROM doc_acl a
                    WHERE a.record_id=d.record_id AND a.group_name IN ({slots}))
      ORDER BY relevance ASC LIMIT ?
    """
    conn = _connection(home)
    try:
        rows = conn.execute(sql, [fts_query, *allowed, 2000]).fetchall()
    finally:
        conn.close()
    grouped: dict[tuple[str, str], dict] = {}
    for r in rows:
        # Identical bytes + identical passage are one textual observation,
        # even if several imported files point to that blob.
        key = (r["sha256"], r["content"])
        if key in grouped:
            grouped[key]["also_record_ids"].append(r["record_id"])
            if r["version"] not in grouped[key]["versions"]:
                grouped[key]["versions"].append(r["version"])
            continue
        grouped[key] = {
            "record_id": r["record_id"], "also_record_ids": [], "family_id": r["family_id"],
            "version": r["version"], "versions": [r["version"]], "title": r["title"],
            "sha256": r["sha256"], "source_system": r["source_system"],
            "source_updated_at": r["source_updated_at"], "occurred_at": r["occurred_at"],
            "origin_id": r["origin_id"], "section": r["section"],
            "excerpt": r["content"][:750],
        }
    return {
        "query": query,
        "matches": list(grouped.values())[:limit],
        "note": "A text match is not evidence that a generated assertion has been checked or proven.",
    }


def versions(home: Path, family: str, *, groups: tuple[str, ...] = ("owner",)) -> list[dict]:
    allowed = _groups(groups)
    slots = ",".join("?" for _ in allowed)
    conn = _connection(home)
    try:
        rows = conn.execute(
            f"""SELECT d.record_id,d.family_id,d.version,d.title,d.sha256,
                       d.source_updated_at,d.ingested_at,d.origin_id
                  FROM docs d WHERE d.family_id=?
                  AND EXISTS (SELECT 1 FROM doc_acl a WHERE a.record_id=d.record_id
                              AND a.group_name IN ({slots}))
                  ORDER BY d.ingested_at, d.record_id""",
            [family, *allowed],
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def compare_revisions(
    home: Path, family: str, query: str, *, groups: tuple[str, ...] = ("owner",)
) -> dict:
    """List visible registered revisions and at most one literal passage each."""
    family = family.strip()
    if not family:
        raise ValueError("Source family required")
    allowed = _groups(groups)
    terms = TOKEN.findall(query.casefold())[:24]
    if not terms:
        raise ValueError("Search terms required")
    fts_query = " OR ".join(f'"{term}"' for term in dict.fromkeys(terms))
    slots = ",".join("?" for _ in allowed)
    scope = f"""d.family_id = ? AND EXISTS (
        SELECT 1 FROM doc_acl a WHERE a.record_id = d.record_id
        AND a.group_name IN ({slots})
    )"""
    fields = ("record_id", "version", "title", "sha256", "source_system",
              "origin_id", "source_updated_at", "occurred_at", "ingested_at")
    revisions = {}
    for record in sorted(records(home), key=lambda r: (r["ingested_at"], r["record_id"])):
        if record["family_id"] != family or not set(allowed).intersection(record["allowed_groups"]):
            continue
        revisions[record["record_id"]] = {
            **{field: record[field] for field in fields},
            "status": "not_indexed" if record["ingest_status"] == "processed" else "extraction_unavailable",
            "match": None,
        }
    if revisions and db_path(home).is_file():
        conn = _connection(home)
        try:
            # SQLite metadata and excerpts must come from the same index snapshot.
            conn.execute("BEGIN")
            indexed = set()
            for row in conn.execute(
                f"SELECT d.record_id,d.sha256 FROM docs d WHERE {scope}", [family, *allowed]
            ):
                rev = revisions.get(row["record_id"])
                if rev and rev["status"] == "not_indexed" and rev["sha256"] == row["sha256"]:
                    rev["status"] = "no_match"
                    indexed.add(row["record_id"])
            if indexed:
                for r in conn.execute(
                    f"""SELECT d.record_id,p.section,p.content
                        FROM passages_fts JOIN passages p ON p.id=passages_fts.rowid
                        JOIN docs d ON d.record_id=p.record_id
                        WHERE passages_fts MATCH ? AND {scope}
                        ORDER BY bm25(passages_fts),p.id""",
                    [fts_query, family, *allowed],
                ):
                    if r["record_id"] not in indexed:
                        continue
                    rev = revisions[r["record_id"]]
                    rev["match"] = {"section": r["section"], "excerpt": r["content"]}
                    rev["status"] = "matched"
                    indexed.remove(r["record_id"])
                    if not indexed:
                        break
        finally:
            conn.close()
    return {
        "schema_version": 1,
        "family_id": family,
        "query": query,
        "revisions": list(revisions.values()),
        "applicable_record_id": None,
        "note": (
            "Search matches passage body text only. No match is not proof of absence. "
            "Passages do not verify a claim or establish which revision applies."
        ),
    }
