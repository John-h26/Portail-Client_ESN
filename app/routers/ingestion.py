"""API d'ingestion REST v1 — authentification par clé d'API (Bearer esn_...).

Endpoints conformes au cahier des charges (§4.2) :
  POST/PUT /api/v1/clients/{client_code}/users
  POST/PUT /api/v1/clients/{client_code}/assets          (clé de réconciliation : serial_number)
  POST/PUT /api/v1/clients/{client_code}/subscriptions
  POST/PUT /api/v1/clients/{client_code}/contracts
  GET/PATCH /api/v1/integration/requests/{ref}
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials

from ..db import get_db
from ..schemas import (
    AssetIngest,
    ContractIngest,
    RequestPatchIn,
    SubscriptionIngest,
    UserIngest,
)
from ..security import audit, bearer_scheme, hash_password, validate_password_strength
from ..webhooks import enqueue_request_event

router = APIRouter(prefix="/clients", tags=["API d'ingestion"])
integration_router = APIRouter(prefix="/integration", tags=["API d'ingestion"])

WRITE_ACTIONS = {"api.request.status_changed", "api.request.updated"}


# ---------------------------------------------------------------------------
# Authentification par clé d'API
# ---------------------------------------------------------------------------
def get_api_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    conn=Depends(get_db),
) -> dict:
    if not credentials or not credentials.credentials.startswith("esn_"):
        raise HTTPException(status_code=401, detail="Clé d'API Bearer requise (format esn_...).")
    token = credentials.credentials
    parts = token.split("_")
    if len(parts) != 3:
        raise HTTPException(status_code=401, detail="Format de clé d'API invalide.")
    prefix = parts[1]
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM api_tokens WHERE token_prefix = %s", (prefix,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Clé d'API inconnue.")
    expected = hashlib.sha256(token.encode()).hexdigest()
    if not secrets.compare_digest(expected, row["token_hash"]):
        raise HTTPException(status_code=401, detail="Clé d'API invalide.")
    if row["revoked_at"]:
        raise HTTPException(status_code=401, detail="Clé d'API révoquée.")
    if row["expires_at"] and row["expires_at"] < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Clé d'API expirée.")
    if row["ip_allowlist"]:
        ip = request.client.host if request.client else None
        if ip not in row["ip_allowlist"]:
            raise HTTPException(status_code=403, detail=f"Adresse IP {ip} non autorisée pour cette clé.")
    with conn.cursor() as cur:
        cur.execute("UPDATE api_tokens SET last_used_at = now() WHERE id = %s", (row["id"],))
    row["_conn"] = conn
    return row


def require_scope(token: dict, scope: str) -> None:
    if scope not in (token.get("scopes") or []):
        raise HTTPException(status_code=403, detail=f"La clé d'API ne possède pas le scope '{scope}'.")


def _resolve_client(conn, token: dict, code: str) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT id::text, code, name FROM clients WHERE upper(code) = upper(%s) AND is_active", (code,))
        client = cur.fetchone()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{code}' introuvable.")
    if token["client_id"] and str(token["client_id"]) != client["id"]:
        raise HTTPException(status_code=403, detail="Cette clé d'API ne couvre pas ce client.")
    return client


def _audit_api(conn, token: dict, action: str, client_id: str, resource_type: str,
               resource_id: str, details: dict, request: Request) -> None:
    audit(conn, action=action, actor_type="api", actor_id=str(token["id"]),
          actor_email=f"api:{token['label']}", client_id=client_id,
          resource_type=resource_type, resource_id=resource_id, details=details, request=request)


def _items(payload) -> list:
    return payload if isinstance(payload, list) else [payload]


# ---------------------------------------------------------------------------
# Utilisateurs
# ---------------------------------------------------------------------------
def _upsert_user(conn, token: dict, client: dict, item: UserIngest) -> dict:
    email = item.email.lower().strip()
    with conn.cursor() as cur:
        cur.execute("SELECT id, primary_client_id FROM users WHERE email = %s", (email,))
        existing = cur.fetchone()

    if existing:
        if token["client_id"] and str(existing["primary_client_id"]) not in (None, client["id"]):
            raise HTTPException(
                status_code=409,
                detail=f"L'utilisateur {email} appartient déjà à un autre client (cloisonnement).",
            )
        updates = {
            "full_name": item.full_name,
            "role": item.role,
            "status": item.status,
            "job_title": item.job_title,
            "department": item.department,
            "manager_name": item.manager_name,
            "phone": item.phone,
            "matricule": item.matricule,
        }
        if item.password:
            validate_password_strength(item.password)
            updates["password_hash"] = hash_password(item.password)
        set_clause = ", ".join(f"{k} = %s" for k in updates)
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE users SET {set_clause} WHERE id = %s RETURNING id::text",
                (*updates.values(), existing["id"]),
            )
            user_id = cur.fetchone()["id"]
            cur.execute(
                "INSERT INTO user_clients (user_id, client_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (existing["id"], client["id"]),
            )
        action = "updated"
    else:
        if item.password:
            validate_password_strength(item.password)
            password_hash = hash_password(item.password)
            status = item.status
        else:
            password_hash = hash_password(secrets.token_urlsafe(24))
            status = "pending"
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (email, full_name, password_hash, role, status, primary_client_id,
                                   job_title, department, manager_name, phone, matricule)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id::text
                """,
                (email, item.full_name, password_hash, item.role, status, client["id"],
                 item.job_title, item.department, item.manager_name, item.phone, item.matricule),
            )
            user_id = cur.fetchone()["id"]
            cur.execute(
                "INSERT INTO user_clients (user_id, client_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (user_id, client["id"]),
            )
        action = "created"
    return {"id": user_id, "email": email, "action": action}


@router.post("/{client_code}/users", summary="Upsert utilisateur(s) (API)")
@router.put("/{client_code}/users", include_in_schema=False)
def ingest_users(client_code: str, payload: UserIngest | list[UserIngest], request: Request,
                 token=Depends(get_api_token), conn=Depends(get_db)):
    require_scope(token, "write")
    client = _resolve_client(conn, token, client_code)
    results = []
    for item in _items(payload):
        result = _upsert_user(conn, token, client, item)
        _audit_api(conn, token, "api.user.upsert", client["id"], "user", result["id"],
                   {"email": result["email"], "action": result["action"]}, request)
        results.append(result)
    return {"client": client["code"], "processed": len(results), "results": results}


# ---------------------------------------------------------------------------
# Parc matériel (clé de réconciliation : serial_number)
# ---------------------------------------------------------------------------
@router.post("/{client_code}/assets", summary="Upsert équipement(s) — clé serial_number")
@router.put("/{client_code}/assets", include_in_schema=False)
def ingest_assets(client_code: str, payload: AssetIngest | list[AssetIngest], request: Request,
                  token=Depends(get_api_token), conn=Depends(get_db)):
    require_scope(token, "write")
    client = _resolve_client(conn, token, client_code)

    results = []
    for item in _items(payload):
        assigned_id = None
        warning = None
        if item.assigned_user_email:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id::text, primary_client_id FROM users WHERE email = %s",
                    (item.assigned_user_email.lower(),),
                )
                assigned_user = cur.fetchone()
            if assigned_user and str(assigned_user["primary_client_id"]) == client["id"]:
                assigned_id = assigned_user["id"]
            else:
                warning = f"Utilisateur {item.assigned_user_email} introuvable dans le client : non affecté."

        with conn.cursor() as cur:
            cur.execute(
                "SELECT assigned_user_id::text, status FROM assets WHERE client_id = %s AND serial_number = %s",
                (client["id"], item.serial_number),
            )
            before = cur.fetchone()

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO assets (client_id, serial_number, hostname, type, brand, model, os,
                                    purchase_date, warranty_end, status, assigned_user_id, last_checkin_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (client_id, serial_number) DO UPDATE SET
                  hostname = EXCLUDED.hostname,
                  type = EXCLUDED.type,
                  brand = EXCLUDED.brand,
                  model = EXCLUDED.model,
                  os = EXCLUDED.os,
                  purchase_date = EXCLUDED.purchase_date,
                  warranty_end = EXCLUDED.warranty_end,
                  status = EXCLUDED.status,
                  assigned_user_id = EXCLUDED.assigned_user_id,
                  last_checkin_at = EXCLUDED.last_checkin_at
                RETURNING id::text, (xmax = 0) AS inserted
                """,
                (client["id"], item.serial_number, item.hostname, item.type, item.brand, item.model,
                 item.os, item.purchase_date, item.warranty_end, item.status, assigned_id, item.last_checkin_at),
            )
            row = cur.fetchone()

        if before and str(before["assigned_user_id"] or "") != str(assigned_id or ""):
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO asset_movements (asset_id, user_id, action, note, actor_email) VALUES (%s,%s,'assigned',%s,%s)",
                    (row["id"], assigned_id, "Synchronisation API", f"api:{token['label']}"),
                )

        result = {
            "id": row["id"],
            "serial_number": item.serial_number,
            "action": "created" if row["inserted"] else "updated",
        }
        if warning:
            result["warning"] = warning
        _audit_api(conn, token, "api.asset.upsert", client["id"], "asset", row["id"],
                   {"serial_number": item.serial_number, "action": result["action"]}, request)
        results.append(result)

    return {"client": client["code"], "processed": len(results), "results": results}


# ---------------------------------------------------------------------------
# Abonnements
# ---------------------------------------------------------------------------
@router.post("/{client_code}/subscriptions", summary="Upsert abonnement(s) — clé vendor + label")
@router.put("/{client_code}/subscriptions", include_in_schema=False)
def ingest_subscriptions(client_code: str, payload: SubscriptionIngest | list[SubscriptionIngest],
                         request: Request, token=Depends(get_api_token), conn=Depends(get_db)):
    require_scope(token, "write")
    client = _resolve_client(conn, token, client_code)
    results = []
    for item in _items(payload):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO subscriptions (client_id, vendor, label, quantity_subscribed,
                                           quantity_assigned, renewal_date, status)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (client_id, vendor, label) DO UPDATE SET
                  quantity_subscribed = EXCLUDED.quantity_subscribed,
                  quantity_assigned = EXCLUDED.quantity_assigned,
                  renewal_date = EXCLUDED.renewal_date,
                  status = EXCLUDED.status
                RETURNING id::text, (xmax = 0) AS inserted
                """,
                (client["id"], item.vendor, item.label, item.quantity_subscribed,
                 item.quantity_assigned, item.renewal_date, item.status),
            )
            row = cur.fetchone()
        _audit_api(conn, token, "api.subscription.upsert", client["id"], "subscription", row["id"],
                   {"label": item.label}, request)
        results.append({"id": row["id"], "label": item.label,
                        "action": "created" if row["inserted"] else "updated"})
    return {"client": client["code"], "processed": len(results), "results": results}


# ---------------------------------------------------------------------------
# Contrats
# ---------------------------------------------------------------------------
@router.post("/{client_code}/contracts", summary="Upsert contrat(s) — clé ref")
@router.put("/{client_code}/contracts", include_in_schema=False)
def ingest_contracts(client_code: str, payload: ContractIngest | list[ContractIngest],
                     request: Request, token=Depends(get_api_token), conn=Depends(get_db)):
    require_scope(token, "write")
    client = _resolve_client(conn, token, client_code)
    results = []
    for item in _items(payload):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO support_contracts (client_id, ref, label, contract_type, starts_on, ends_on,
                                               notice_days, included_quantity, consumed_quantity, unit, status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (client_id, ref) DO UPDATE SET
                  label = EXCLUDED.label,
                  contract_type = EXCLUDED.contract_type,
                  starts_on = EXCLUDED.starts_on,
                  ends_on = EXCLUDED.ends_on,
                  notice_days = EXCLUDED.notice_days,
                  included_quantity = EXCLUDED.included_quantity,
                  consumed_quantity = EXCLUDED.consumed_quantity,
                  unit = EXCLUDED.unit,
                  status = EXCLUDED.status
                RETURNING id::text, (xmax = 0) AS inserted
                """,
                (client["id"], item.ref, item.label, item.contract_type, item.starts_on, item.ends_on,
                 item.notice_days, item.included_quantity, item.consumed_quantity, item.unit, item.status),
            )
            row = cur.fetchone()
        _audit_api(conn, token, "api.contract.upsert", client["id"], "contract", row["id"],
                   {"ref": item.ref}, request)
        results.append({"id": row["id"], "ref": item.ref,
                        "action": "created" if row["inserted"] else "updated"})
    return {"client": client["code"], "processed": len(results), "results": results}


# ---------------------------------------------------------------------------
# Demandes (lecture / mise à jour statut depuis le PSA)
# ---------------------------------------------------------------------------
def _allowed_request(conn, token: dict, row: dict) -> None:
    if token["client_id"] and str(token["client_id"]) != str(row["client_id"]):
        raise HTTPException(status_code=403, detail="Demande hors du périmètre de cette clé d'API.")


@integration_router.get("/requests", summary="Lister les demandes (API PSA)")
def integration_list_requests(status: str | None = None, updated_since: str | None = None,
                              limit: int = Query(100, ge=1, le=500),
                              token=Depends(get_api_token), conn=Depends(get_db)):
    require_scope(token, "read")
    conditions = ["1=1"]
    params: dict = {"limit": limit}
    if token["client_id"]:
        conditions.append("r.client_id = %(client_id)s")
        params["client_id"] = token["client_id"]
    if status:
        conditions.append("r.status = %(status)s")
        params["status"] = status
    if updated_since:
        conditions.append("r.updated_at >= %(updated_since)s")
        params["updated_since"] = updated_since
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT r.id::text, r.ref, r.type, r.status, r.priority, r.subject,
                   r.created_at, r.updated_at, r.psa_ticket_ref,
                   c.code AS client_code, c.name AS client_name
              FROM requests r JOIN clients c ON c.id = r.client_id
             WHERE {' AND '.join(conditions)}
             ORDER BY r.updated_at DESC LIMIT %(limit)s
            """,
            params,
        )
        return cur.fetchall()


@integration_router.get("/requests/{ref}", summary="Lire une demande (API PSA)")
def integration_get_request(ref: str, token=Depends(get_api_token), conn=Depends(get_db)):
    require_scope(token, "read")
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM v_requests WHERE ref = %s", (ref,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Demande introuvable.")
        _allowed_request(conn, token, row)
        cur.execute(
            "SELECT status_from, status_to, comment, actor_email, created_at "
            "FROM request_events WHERE request_id = %s ORDER BY created_at",
            (row["id"],),
        )
        row["events"] = cur.fetchall()
        return row


@integration_router.patch("/requests/{ref}", summary="Mettre à jour une demande (API PSA)")
def integration_patch_request(ref: str, payload: RequestPatchIn, request: Request,
                              token=Depends(get_api_token), conn=Depends(get_db)):
    require_scope(token, "write")
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM requests WHERE ref = %s", (ref,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Demande introuvable.")
    _allowed_request(conn, token, row)

    updates: dict = {}
    if payload.status:
        if payload.status != row["status"]:
            updates["status"] = payload.status
    if payload.psa_ticket_ref:
        updates["psa_ticket_ref"] = payload.psa_ticket_ref
    if payload.assigned_to_email:
        with conn.cursor() as cur:
            cur.execute("SELECT id, primary_client_id FROM users WHERE email = %s", (payload.assigned_to_email.lower(),))
            assignee = cur.fetchone()
        if not assignee or str(assignee["primary_client_id"]) != str(row["client_id"]):
            raise HTTPException(status_code=422, detail="Assigné introuvable dans ce client.")
        updates["assigned_to"] = assignee["id"]

    if not updates:
        raise HTTPException(status_code=400, detail="Aucune modification fournie.")

    fields = ", ".join(f"{k} = %s" for k in updates)
    with conn.cursor() as cur:
        cur.execute(
            f"UPDATE requests SET {fields}, closed_at = CASE WHEN %s IN ('closed','cancelled') THEN now() ELSE closed_at END WHERE id = %s",
            (*updates.values(), updates.get("status"), row["id"]),
        )
        cur.execute(
            """
            INSERT INTO request_events (request_id, status_from, status_to, comment, actor_email)
            VALUES (%s,%s,%s,%s,%s)
            """,
            (row["id"], row["status"], updates.get("status", row["status"]),
             payload.comment or "Mise à jour API PSA", f"api:{token['label']}"),
        )
    if "status" in updates:
        enqueue_request_event(conn, row["id"], "request.status_changed")
    _audit_api(conn, token, "api.request.status_changed" if "status" in updates else "api.request.updated",
               row["client_id"], "request", row["id"],
               {"ref": ref, "changes": {k: str(v) for k, v in updates.items()}}, request)
    return {"ok": True, "ref": ref, "status": updates.get("status", row["status"])}
