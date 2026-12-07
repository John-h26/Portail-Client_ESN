"""Clients (tenants)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from ..db import get_db
from ..schemas import ClientCreateIn
from ..security import allowed_client_ids, audit, get_current_user, require_admin, resolve_scope

router = APIRouter(prefix="/clients", tags=["Clients"])


@router.get("", summary="Clients accessibles au profil connecté")
def list_clients(user=Depends(get_current_user), conn=Depends(get_db)):
    ids = allowed_client_ids(conn, user)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.id::text, c.code, c.name, c.is_esn,
                   (SELECT count(*) FROM assets a WHERE a.client_id = c.id) AS assets_count,
                   (SELECT count(*) FROM users u
                     WHERE u.primary_client_id = c.id OR EXISTS (
                       SELECT 1 FROM user_clients uc WHERE uc.client_id = c.id AND uc.user_id = u.id
                     )) AS users_count
              FROM clients c
             WHERE c.id = ANY(%s::uuid[]) AND c.is_active
             ORDER BY c.name
            """,
            (ids,),
        )
        return cur.fetchall()


@router.post("", summary="Créer un client (Admin ESN)", status_code=201)
def create_client(payload: ClientCreateIn, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM clients WHERE code = %s", (payload.code,))
        if cur.fetchone():
            raise HTTPException(status_code=409, detail="Ce code client existe déjà.")
        cur.execute(
            "INSERT INTO clients (code, name) VALUES (%s, %s) RETURNING id::text, code, name",
            (payload.code, payload.name),
        )
        row = cur.fetchone()
    audit(conn, action="client.create", user=user, resource_type="client", resource_id=row["id"], request=request)
    return row


@router.get("/{client_id}", summary="Détail d'un client")
def get_client(client_id: str, user=Depends(get_current_user), conn=Depends(get_db)):
    resolve_scope(conn, user, client_id)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id::text, code, name, is_esn, created_at FROM clients WHERE id = %s",
            (client_id,),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Client introuvable.")
    return row
