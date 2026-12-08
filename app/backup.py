"""Sauvegarde / restauration logique de la base et état du mode démonstration."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from psycopg import sql
from psycopg.types.json import Jsonb

from . import config
from .seed import TABLES_TO_TRUNCATE

BACKUP_DIR = config.BASE_DIR / "backups"
BACKUP_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.json$")
BACKUP_FORMAT = "portail-esn-backup"

# Ordre d'insertion : parents avant enfants (inverse de l'ordre de truncate).
INSERT_TABLES = list(reversed(TABLES_TO_TRUNCATE)) + ["portal_settings"]
TABLES_ALL = TABLES_TO_TRUNCATE + ["portal_settings"]


def _ensure_dir() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    return BACKUP_DIR


def _encode(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    return value


def _decode(value, data_type: str):
    if data_type == "jsonb":
        return Jsonb(value)
    return value


def _cast(data_type: str, udt_name: str) -> str:
    if data_type == "uuid":
        return "::uuid"
    if data_type == "timestamp with time zone":
        return "::timestamptz"
    if data_type == "timestamp without time zone":
        return "::timestamp"
    if data_type == "date":
        return "::date"
    if data_type == "numeric":
        return "::numeric"
    if data_type == "jsonb":
        return "::jsonb"
    if data_type == "ARRAY" and udt_name.startswith("_"):
        return f"::{udt_name[1:]}[]"
    return ""


def _table_columns(conn) -> dict[tuple[str, str], tuple[str, str]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_name, column_name, data_type, udt_name
              FROM information_schema.columns
             WHERE table_schema = 'public'
            """
        )
        rows = cur.fetchall()
    return {(row["table_name"], row["column_name"]): (row["data_type"], row["udt_name"]) for row in rows}


def create_backup(conn) -> dict:
    """Écrit un instantané JSON de toutes les tables métier dans le dossier backups/."""
    directory = _ensure_dir()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
        )
        existing = {row["table_name"] for row in cur.fetchall()}

        tables: dict[str, dict] = {}
        for table in INSERT_TABLES:
            if table not in existing:
                continue
            cur.execute(sql.SQL("SELECT * FROM {}").format(sql.Identifier(table)))
            rows = cur.fetchall()
            columns = [desc.name for desc in cur.description]
            tables[table] = {
                "columns": columns,
                "rows": [[_encode(value) for value in row.values()] for row in rows],
            }

    created_at = datetime.now(timezone.utc)
    filename = f"backup_{created_at.strftime('%Y%m%d_%H%M%S_%f')}.json"
    payload = {
        "format": BACKUP_FORMAT,
        "version": 1,
        "created_at": created_at.isoformat(),
        "tables": tables,
    }
    path = directory / filename
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return {
        "name": filename,
        "size": path.stat().st_size,
        "created_at": created_at.isoformat(),
        "tables": len(tables),
    }


def get_backup_path(name: str) -> Path:
    if not name or not BACKUP_NAME_RE.match(name) or Path(name).name != name:
        raise HTTPException(status_code=400, detail="Nom de sauvegarde invalide.")
    path = BACKUP_DIR / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Sauvegarde introuvable.")
    return path


def list_backups(limit: int = 50) -> list[dict]:
    directory = _ensure_dir()
    items = []
    for path in sorted(directory.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        stat = path.stat()
        items.append(
            {
                "name": path.name,
                "size": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            }
        )
    return items


def restore_backup(conn, name: str) -> dict:
    """Restaure un instantané JSON : truncate des tables puis réinsertion des lignes."""
    path = get_backup_path(name)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail="Fichier de sauvegarde illisible.") from exc
    if payload.get("format") != BACKUP_FORMAT:
        raise HTTPException(status_code=400, detail="Format de sauvegarde non reconnu.")

    tables = payload.get("tables") or {}
    column_types = _table_columns(conn)
    existing_tables = {table for table, _ in column_types}

    targets = [table for table in TABLES_ALL if table in existing_tables]
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(
                sql.SQL(", ").join(sql.Identifier(table) for table in targets)
            )
        )

    inserted_rows = 0
    with conn.cursor() as cur:
        for table in INSERT_TABLES:
            data = tables.get(table)
            if not data:
                continue
            backup_columns = data.get("columns") or []
            keep = [column for column in backup_columns if (table, column) in column_types]
            if not keep:
                continue
            indexes = [backup_columns.index(column) for column in keep]

            rows = []
            for row in data.get("rows") or []:
                values = []
                for index, column in zip(indexes, keep):
                    data_type, _udt = column_types[(table, column)]
                    values.append(_decode(row[index], data_type))
                rows.append(tuple(values))
            if not rows:
                continue

            placeholders = []
            for column in keep:
                data_type, udt_name = column_types[(table, column)]
                cast = _cast(data_type, udt_name)
                placeholders.append(sql.SQL("%s") + sql.SQL(cast))

            query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                sql.Identifier(table),
                sql.SQL(", ").join(sql.Identifier(column) for column in keep),
                sql.SQL(", ").join(placeholders),
            )
            cur.executemany(query, rows)
            inserted_rows += len(rows)

        # Réaligne les séquences des colonnes serial / identity.
        cur.execute(
            """
            SELECT table_name, column_name
              FROM information_schema.columns
             WHERE table_schema = 'public'
               AND (column_default LIKE 'nextval%%' OR is_identity = 'YES')
            """
        )
        for row in cur.fetchall():
            table, column = row["table_name"], row["column_name"]
            if table not in targets:
                continue
            cur.execute(
                sql.SQL(
                    "SELECT setval(pg_get_serial_sequence(%s, %s), "
                    "COALESCE(MAX({col}), 1), MAX({col}) IS NOT NULL) FROM {table}"
                ).format(col=sql.Identifier(column), table=sql.Identifier(table)),
                (table, column),
            )

        # Séquence dédiée aux références de demandes (DEM-xxx).
        cur.execute(
            "SELECT setval('request_ref_seq', "
            "GREATEST(COALESCE((SELECT MAX(substring(ref from 5)::int) FROM requests), 205), 205))"
        )

    return {"tables": len(targets), "rows": inserted_rows}
