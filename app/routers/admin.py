"""Administration ESN : clés d'API, audit, webhooks, supervision."""
from __future__ import annotations

import hashlib
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from ..backup import create_backup, get_backup_path, list_backups, restore_backup
from ..db import get_db
from ..schemas import (
    ApiTokenCreateIn,
    DemoModeIn,
    PortalSettingsUpdateIn,
    RestoreBackupIn,
    WebhookEndpointCreateIn,
)
from ..security import audit, get_current_user, require_admin

router = APIRouter(prefix="/admin", tags=["Exploitation ESN"])


@router.get("/overview", summary="Supervision technique (Admin ESN)")
def overview(user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
              (SELECT count(*) FROM clients WHERE is_active) AS clients,
              (SELECT count(*) FROM users WHERE status='active') AS users_active,
              (SELECT count(*) FROM users WHERE status='pending') AS users_pending,
              (SELECT count(*) FROM assets) AS assets,
              (SELECT count(*) FROM requests WHERE status NOT IN ('closed','cancelled')) AS requests_open,
              (SELECT count(*) FROM api_tokens WHERE revoked_at IS NULL) AS tokens_active,
              (SELECT count(*) FROM webhook_deliveries WHERE status IN ('pending','failed')) AS webhooks_pending,
              (SELECT count(*) FROM webhook_deliveries WHERE status='sent') AS webhooks_sent,
              (SELECT count(*) FROM audit_log WHERE occurred_at > now() - interval '24 hours') AS audit_24h
            """
        )
        counters = cur.fetchone()
        cur.execute("SELECT role, count(*) AS n FROM users GROUP BY role ORDER BY role")
        by_role = {r["role"]: r["n"] for r in cur.fetchall()}
        cur.execute("SELECT status, count(*) AS n FROM requests GROUP BY status")
        requests_by_status = {r["status"]: r["n"] for r in cur.fetchall()}
    return {"counters": counters, "users_by_role": by_role, "requests_by_status": requests_by_status}


@router.get("/api-tokens", summary="Lister les clés d'API")
def list_tokens(user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.id::text, t.label, t.token_prefix, t.scopes, t.ip_allowlist,
                   t.last_used_at, t.expires_at, t.revoked_at, t.created_at,
                   c.code AS client_code, c.name AS client_name, u.email AS created_by_email
              FROM api_tokens t
              LEFT JOIN clients c ON c.id = t.client_id
              LEFT JOIN users u ON u.id = t.created_by
             ORDER BY t.created_at DESC
            """
        )
        return cur.fetchall()


@router.post("/api-tokens", summary="Générer une clé d'API (affichée une seule fois)", status_code=201)
def create_token(payload: ApiTokenCreateIn, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    prefix = secrets.token_hex(5)
    secret = secrets.token_urlsafe(32)
    token = f"esn_{prefix}_{secret}"
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO api_tokens (client_id, label, token_prefix, token_hash, scopes, ip_allowlist,
                                    created_by, expires_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id::text
            """,
            (payload.client_id, payload.label, prefix, token_hash, payload.scopes,
             payload.ip_allowlist, user["id"], payload.expires_at),
        )
        token_id = cur.fetchone()["id"]
    audit(conn, action="api_token.create", user=user, client_id=payload.client_id,
          resource_type="api_token", resource_id=token_id,
          details={"label": payload.label, "scopes": payload.scopes}, request=request)
    return {
        "id": token_id,
        "token": token,
        "label": payload.label,
        "scopes": payload.scopes,
        "warning": "Cette clé ne sera plus affichée. Conservez-la de façon sécurisée.",
    }


@router.delete("/api-tokens/{token_id}", summary="Révoquer une clé d'API")
def revoke_token(token_id: str, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE api_tokens SET revoked_at = now() WHERE id = %s AND revoked_at IS NULL RETURNING label",
            (token_id,),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Clé introuvable ou déjà révoquée.")
    audit(conn, action="api_token.revoke", user=user, resource_type="api_token",
          resource_id=token_id, details={"label": row["label"]}, request=request)
    return {"ok": True}


@router.get("/audit", summary="Journal d'audit")
def audit_log(
    client_id: str | None = None,
    action: str | None = None,
    actor_type: str | None = None,
    search: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user),
    conn=Depends(get_db),
):
    require_admin(user)
    conditions = ["1=1"]
    params: dict = {"limit": limit, "offset": offset}
    if client_id and client_id.upper() != "ALL":
        conditions.append("a.client_id = %(client_id)s")
        params["client_id"] = client_id
    if action:
        conditions.append("a.action ILIKE %(action)s")
        params["action"] = f"%{action}%"
    if actor_type:
        conditions.append("a.actor_type = %(actor_type)s")
        params["actor_type"] = actor_type
    if search:
        conditions.append("(a.actor_email ILIKE %(q)s OR a.resource_id ILIKE %(q)s OR a.action ILIKE %(q)s)")
        params["q"] = f"%{search}%"
    where = " AND ".join(conditions)
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) AS n FROM audit_log a WHERE {where}", params)
        total = cur.fetchone()["n"]
        cur.execute(
            f"""
            SELECT a.id, a.occurred_at, a.actor_type, a.actor_email, a.action,
                   a.resource_type, a.resource_id, a.details, a.ip, c.name AS client_name
              FROM audit_log a LEFT JOIN clients c ON c.id = a.client_id
             WHERE {where}
             ORDER BY a.occurred_at DESC LIMIT %(limit)s OFFSET %(offset)s
            """,
            params,
        )
        rows = cur.fetchall()
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


@router.get("/webhook-endpoints", summary="Lister les endpoints webhook")
def list_webhook_endpoints(user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT e.id::text, e.label, e.url, e.is_active, e.created_at,
                   c.code AS client_code, c.name AS client_name,
                   (SELECT count(*) FROM webhook_deliveries d WHERE d.endpoint_id = e.id) AS deliveries
              FROM webhook_endpoints e LEFT JOIN clients c ON c.id = e.client_id
             ORDER BY e.created_at
            """
        )
        return cur.fetchall()


@router.post("/webhook-endpoints", summary="Créer un endpoint webhook", status_code=201)
def create_webhook_endpoint(payload: WebhookEndpointCreateIn, request: Request,
                            user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO webhook_endpoints (client_id, label, url, secret) VALUES (%s,%s,%s,%s) RETURNING id::text",
            (payload.client_id, payload.label, payload.url, payload.secret),
        )
        endpoint_id = cur.fetchone()["id"]
    audit(conn, action="webhook_endpoint.create", user=user, client_id=payload.client_id,
          resource_type="webhook_endpoint", resource_id=endpoint_id,
          details={"url": payload.url}, request=request)
    return {"id": endpoint_id}


@router.get("/webhook-deliveries", summary="File des livraisons webhook")
def list_webhook_deliveries(limit: int = Query(100, ge=1, le=500),
                            user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT d.id, d.status, d.attempts, d.response_code, d.last_error,
                   d.created_at, d.sent_at, d.next_attempt,
                   e.label AS endpoint_label, e.url,
                   r.ref AS request_ref
              FROM webhook_deliveries d
              JOIN webhook_endpoints e ON e.id = d.endpoint_id
              JOIN requests r ON r.id = d.request_id
             ORDER BY d.id DESC LIMIT %s
            """,
            (limit,),
        )
        return cur.fetchall()


@router.get("/webhook-received", summary="Payloads reçus par le simulateur PSA")
def webhook_received(limit: int = Query(50, ge=1, le=200),
                     user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute("SELECT id, received_at, signature, payload FROM webhook_received ORDER BY id DESC LIMIT %s", (limit,))
        return cur.fetchall()


@router.get("/sync-logs", summary="Derniers appels de l'API d'ingestion")
def sync_logs(limit: int = Query(100, ge=1, le=500),
              user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT a.id, a.occurred_at, a.action, a.resource_type, a.resource_id,
                   a.details, a.actor_email, c.name AS client_name
              FROM audit_log a LEFT JOIN clients c ON c.id = a.client_id
             WHERE a.actor_type = 'api'
             ORDER BY a.occurred_at DESC LIMIT %s
            """,
            (limit,),
        )
        return cur.fetchall()


@router.get("/portal-settings", summary="Paramètres de branding du portail (Admin)")
def get_portal_settings(user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute("SELECT key, value FROM portal_settings")
        return {row["key"]: row["value"] for row in cur.fetchall()}


@router.put("/portal-settings", summary="Mettre à jour le branding du portail (Admin)")
def update_portal_settings(payload: PortalSettingsUpdateIn, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO portal_settings (key, value) VALUES ('brand_name', %s), ('logo_path', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
            (payload.brand_name, payload.logo_path),
        )
    audit(conn, action="portal_settings.update", user=user, client_id=None, resource_type="portal_settings", resource_id=None,
          details={"brand_name": payload.brand_name, "logo_path": payload.logo_path}, request=request)
    return {"brand_name": payload.brand_name, "logo_path": payload.logo_path}


@router.post("/reset-data", summary="Réinitialiser le jeu de données de démonstration (Admin ESN)")
def reset_demo_data(request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    """Vide la base et recharge le jeu de démonstration (clients, comptes, parc, contrats, demandes)."""
    require_admin(user)
    from ..seed import reset as reset_seed
    from ..seed import seed as seed_demo

    reset_seed(conn)
    seed_demo(conn)
    audit(conn, action="admin.reset_data", user=user, client_id=None,
          resource_type="database", details={"scope": "demo"}, request=request)
    return {"ok": True}


@router.get("/backups", summary="Lister les sauvegardes de la base (Admin ESN)")
def get_backups(user=Depends(get_current_user)):
    require_admin(user)
    return {"items": list_backups()}


@router.post("/backups", summary="Créer une sauvegarde de la base (Admin ESN)", status_code=201)
def post_backup(request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    info = create_backup(conn)
    audit(conn, action="admin.backup", user=user, client_id=None,
          resource_type="database", details=info, request=request)
    return info


@router.get("/backups/{name}", summary="Télécharger une sauvegarde (Admin ESN)")
def download_backup(name: str, user=Depends(get_current_user)):
    require_admin(user)
    path = get_backup_path(name)
    return FileResponse(path, media_type="application/json", filename=name)


@router.post("/restore", summary="Restaurer une sauvegarde de la base (Admin ESN)")
def post_restore(payload: RestoreBackupIn, request: Request,
                 user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    info = restore_backup(conn, payload.name)
    audit(conn, action="admin.restore", user=user, client_id=None,
          resource_type="database", details={"name": payload.name, **info}, request=request)
    return {"ok": True, **info}


@router.get("/demo-mode", summary="État du mode démonstration (Admin ESN)")
def get_demo_mode(user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute("SELECT value FROM portal_settings WHERE key = 'demo_mode'")
        row = cur.fetchone()
    return {"enabled": bool(row and str(row["value"]).lower() in ("true", "1", "on"))}


@router.put("/demo-mode", summary="Activer / désactiver le mode démonstration (Admin ESN)")
def set_demo_mode(payload: DemoModeIn, request: Request,
                  user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    value = "true" if payload.enabled else "false"
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO portal_settings (key, value) VALUES ('demo_mode', %s)
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
            """,
            (value,),
        )
    audit(conn, action="admin.demo_mode", user=user, client_id=None,
          resource_type="portal_settings", details={"enabled": payload.enabled}, request=request)
    return {"enabled": payload.enabled}
