#!/usr/bin/env python3
"""CLI de gestion du Portail Client ESN.

Usage :
  python manage.py initdb            # démarre PostgreSQL embarqué + schéma + jeu de démo
  python manage.py initdb --reset    # réinitialise complètement la base
  python manage.py run               # lance l'API + le portail (http://127.0.0.1:8000)
  python manage.py seed              # (re)charge le jeu de démonstration
  python manage.py psql -c "..."     # console SQL
  python manage.py stop              # arrête le serveur PostgreSQL embarqué
"""
from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import signal
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

ENV_FILE = BASE_DIR / ".env.local"
PGDATA = BASE_DIR / "pgdata"
DB_NAME = "portail_esn"

BANNER = """
╔══════════════════════════════════════════════════════════════════════╗
║              PORTAIL CLIENT ESN — MAQUETTE FONCTIONNELLE             ║
║                  PostgreSQL 16 · FastAPI · RBAC · API                ║
╚══════════════════════════════════════════════════════════════════════╝
"""


def _read_env() -> dict[str, str]:
    data: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                data[key.strip()] = value.strip()
    return data


def _write_env(values: dict[str, str]) -> None:
    merged = _read_env()
    merged.update(values)
    if not merged.get("JWT_SECRET"):
        merged["JWT_SECRET"] = secrets.token_hex(32)
    ENV_FILE.write_text(
        "# Généré par manage.py — ne pas versionner\n"
        + "\n".join(f"{k}={v}" for k, v in merged.items())
        + "\n",
        encoding="utf-8",
    )
    os.environ.update(merged)


def _start_pg():
    import pgserver

    return pgserver.get_server(PGDATA, cleanup_mode=None)


def _database_url(server) -> str:
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    info = conninfo_to_dict(server.get_uri())
    info["dbname"] = DB_NAME
    return make_conninfo(**info)


def _ensure_database(server) -> str:
    import psycopg

    base_uri = server.get_uri()
    with psycopg.connect(base_uri, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{DB_NAME}"')
    return _database_url(server)


def _apply_schema(url: str, drop: bool = False) -> None:
    import psycopg

    schema = (BASE_DIR / "db" / "schema.sql").read_text(encoding="utf-8")
    with psycopg.connect(url, autocommit=True) as conn:
        if drop:
            conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        conn.execute(schema)


def _db_counts(url: str) -> dict:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(url, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT (SELECT count(*) FROM clients) AS clients, "
            "(SELECT count(*) FROM users) AS users, "
            "(SELECT count(*) FROM assets) AS assets, "
            "(SELECT count(*) FROM requests) AS requests"
        ).fetchone()
    return row


def _seed(url: str) -> dict:
    import psycopg
    from psycopg.rows import dict_row

    from app.seed import seed

    with psycopg.connect(url, row_factory=dict_row) as conn:
        result = seed(conn)
    return result


def _reset(url: str) -> None:
    import psycopg

    from app.seed import reset

    with psycopg.connect(url) as conn:
        reset(conn)
        conn.commit()


def initdb(reset: bool = False, seed_data: bool = True) -> str:
    print(BANNER)
    server = _start_pg()
    url = _ensure_database(server)
    _write_env({
        "DATABASE_URL": url,
        "ENFORCE_MFA": _read_env().get("ENFORCE_MFA", "false"),
        "WEBHOOK_POLL_SECONDS": "5",
    })
    os.environ["DATABASE_URL"] = url

    if reset:
        _apply_schema(url, drop=True)
    else:
        _apply_schema(url, drop=False)

    counts = _db_counts(url)
    if reset:
        _reset(url)
        counts = _db_counts(url)

    if seed_data and counts["clients"] == 0:
        result = _seed(url)
        counts = _db_counts(url)
        print("\n✅ Base initialisée et jeu de démonstration chargé.")
        print(f"   Comptes de démo — mot de passe : {result['password']}")
        print("   • c.moreau@esn-services.fr   → Admin ESN")
        print("   • s.martin@acme-ind.fr       → Gestionnaire (ACME)")
        print("   • m.lefebvre@acme-ind.fr     → Gestionnaire lecture seule (ACME)")
        print("   • c.dubois@acme-ind.fr       → User (ACME)")
        print("   • l.bernard@novasante.fr     → Gestionnaire (NOVA)")
        print(f"   Jeton API démo : {result['token']}")
        print(f"   Jeton NOVA lecture seule : {result['token_nova']}")
    else:
        print("\nℹ️  Base déjà initialisée (utilisez --reset pour repartir de zéro).")

    print(f"\n   PostgreSQL : {url.split('?')[0]}")
    print(f"   Clients : {counts['clients']} · Utilisateurs : {counts['users']} · "
          f"Équipements : {counts['assets']} · Demandes : {counts['requests']}")
    print(f"   Fichier de configuration : {ENV_FILE}\n")
    return url


def run(host: str, port: int, reload: bool) -> None:
    import uvicorn

    server = _start_pg()
    url = _ensure_database(server)
    env = _read_env()
    _write_env({
        "DATABASE_URL": url,
        "ENFORCE_MFA": env.get("ENFORCE_MFA", "false"),
        "WEBHOOK_POLL_SECONDS": env.get("WEBHOOK_POLL_SECONDS", "5"),
    })
    _apply_schema(url, drop=False)
    if _db_counts(url)["clients"] == 0:
        result = _seed(url)
        print(f"Jeu de démonstration chargé. Mot de passe : {result['password']}")

    print(BANNER)
    print(f"   Portail   : http://{host if host != '0.0.0.0' else '127.0.0.1'}:{port}")
    print(f"   API docs  : http://{host if host != '0.0.0.0' else '127.0.0.1'}:{port}/api/docs")
    print("   Arrêt     : Ctrl+C\n")
    uvicorn.run("app.main:app", host=host, port=port, reload=reload)


def main() -> None:
    parser = argparse.ArgumentParser(description="Portail Client ESN — gestion")
    sub = parser.add_subparsers(dest="command")

    p_init = sub.add_parser("initdb", help="Initialiser PostgreSQL, le schéma et les données de démo")
    p_init.add_argument("--reset", action="store_true", help="Réinitialiser entièrement la base")
    p_init.add_argument("--no-seed", action="store_true", help="Ne pas charger le jeu de démonstration")

    p_run = sub.add_parser("run", help="Lancer le serveur web")
    p_run.add_argument("--host", default="127.0.0.1")
    p_run.add_argument("--port", type=int, default=8000)
    p_run.add_argument("--reload", action="store_true")

    p_seed = sub.add_parser("seed", help="Recharger le jeu de démonstration")
    p_seed.add_argument("--force", action="store_true", help="Écraser les données existantes")

    sub.add_parser("reset-db", help="Vider et recharger la base")

    p_psql = sub.add_parser("psql", help="Exécuter une requête SQL")
    p_psql.add_argument("-c", "--command", required=True)

    sub.add_parser("stop", help="Arrêter PostgreSQL embarqué")

    p_token = sub.add_parser("api-token", help="Créer une clé d'API")
    p_token.add_argument("--label", required=True)
    p_token.add_argument("--client", help="Code client (ACME, NOVA...) ; vide = tous")
    p_token.add_argument("--read-only", action="store_true")

    args = parser.parse_args()
    command = args.command or "run"

    if command == "initdb":
        initdb(reset=args.reset, seed_data=not args.no_seed)

    elif command == "run":
        run(args.host, args.port, args.reload)

    elif command == "seed":
        import psycopg
        from psycopg.rows import dict_row

        url = initdb(reset=False, seed_data=False)
        if _db_counts(url)["clients"] and not args.force:
            print("⚠️  La base contient déjà des données. Utilisez --force pour tout écraser.")
            return
        if args.force:
            _reset(url)
        result = _seed(url)
        print(f"✅ Jeu de démonstration chargé (mot de passe : {result['password']}).")

    elif command == "reset-db":
        url = initdb(reset=True, seed_data=True)
        print("✅ Base réinitialisée.")

    elif command == "psql":
        import psycopg
        from psycopg.rows import dict_row

        url = initdb(reset=False, seed_data=False)
        with psycopg.connect(url, row_factory=dict_row) as conn:
            cur = conn.execute(args.command)
            if cur.description:
                rows = cur.fetchall()
                if rows:
                    columns = list(rows[0].keys())
                    print(" | ".join(columns))
                    print("-+-".join("-" * len(c) for c in columns))
                    for row in rows:
                        print(" | ".join(str(row[c]) for c in columns))
                    print(f"({len(rows)} ligne{'s' if len(rows) > 1 else ''})")
            else:
                print("OK")

    elif command == "stop":
        import pgserver

        try:
            server = pgserver.get_server(PGDATA, cleanup_mode=None)
            pid = server.get_pid()
            if pid:
                os.kill(pid, signal.SIGTERM)
                print(f"PostgreSQL arrêté (PID {pid}).")
            else:
                print("PostgreSQL n'est pas démarré.")
        except Exception as exc:
            print(f"PostgreSQL n'est pas démarré ({exc}).")

    elif command == "api-token":
        import psycopg
        from psycopg.rows import dict_row

        url = initdb(reset=False, seed_data=False)
        prefix = secrets.token_hex(5)
        token = f"esn_{prefix}_{secrets.token_urlsafe(32)}"
        scopes = ["read"] if args.read_only else ["read", "write"]
        with psycopg.connect(url, row_factory=dict_row) as conn:
            client_id = None
            if args.client:
                row = conn.execute("SELECT id::text FROM clients WHERE upper(code)=upper(%s)", (args.client,)).fetchone()
                if not row:
                    print(f"Client inconnu : {args.client}")
                    return
                client_id = row["id"]
            conn.execute(
                "INSERT INTO api_tokens (client_id, label, token_prefix, token_hash, scopes) VALUES (%s,%s,%s,%s,%s)",
                (client_id, args.label, prefix, hashlib.sha256(token.encode()).hexdigest(), scopes),
            )
        print(f"Clé d'API créée : {token}")
        print(f"Scopes : {scopes} · Client : {args.client or 'tous'}")


if __name__ == "__main__":
    main()
