"""Annuaire utilisateurs, rattachement multi-clients et RBAC."""
from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .. import config
from ..db import get_db
from ..schemas import UserCreateIn, UserUpdateIn
from ..security import (
    allowed_client_ids,
    audit,
    ensure_client_access,
    get_current_user,
    hash_password,
    require_perm,
    require_staff,
    resolve_scope,
    serialize_user,
    validate_password_strength,
)

router = APIRouter(prefix="/users", tags=["Utilisateurs & RBAC"])

USER_COLUMNS = """
SELECT u.id::text, u.email, u.full_name, u.role, u.status,
       u.primary_client_id::text, c.code AS primary_client_code, c.name AS primary_client_name,
       u.job_title, u.department, u.manager_name, u.phone, u.matricule,
       u.mfa_enabled, u.last_login_at, u.created_at,
       COALESCE(
         (SELECT array_agg(DISTINCT cl.name ORDER BY cl.name)
            FROM clients cl
           WHERE cl.id = u.primary_client_id
              OR EXISTS (SELECT 1 FROM user_clients uc WHERE uc.user_id = u.id AND uc.client_id = cl.id)
         ), '{}') AS client_names,
       COALESCE(
         (SELECT array_agg(DISTINCT cl.id::text)
            FROM clients cl
           WHERE cl.id = u.primary_client_id
              OR EXISTS (SELECT 1 FROM user_clients uc WHERE uc.user_id = u.id AND uc.client_id = cl.id)
         ), '{}') AS client_ids,
       (SELECT count(*) FROM assets a WHERE a.assigned_user_id = u.id) AS assets_count
  FROM users u
  LEFT JOIN clients c ON c.id = u.primary_client_id
"""


def _serialize(row: dict) -> dict:
    data = dict(row)
    data["role_label"] = config.ROLE_LABELS.get(data["role"], data["role"])
    return data


def _next_temp_password() -> str:
    return "Esn-" + secrets.token_urlsafe(9) + "!1"


@router.get("", summary="Annuaire avec filtres combinables (client, profil, statut, recherche)")
def list_users(
    client_id: str | None = None,
    role: str | None = None,
    status: str | None = None,
    search: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    user=Depends(get_current_user),
    conn=Depends(get_db),
):
    ids = resolve_scope(conn, user, client_id)
    conditions = []
    params: dict = {"ids": ids, "me": str(user["id"])}

    if user["role"] == "user":
        conditions.append("u.id = %(me)s::uuid")
    elif user["role"] != "admin":
        conditions.append("u.role <> 'admin'")
        conditions.append(
            "(u.primary_client_id = ANY(%(ids)s::uuid[]) OR EXISTS "
            "(SELECT 1 FROM user_clients uc WHERE uc.user_id = u.id AND uc.client_id = ANY(%(ids)s::uuid[])))"
        )
    elif client_id and client_id.upper() != "ALL":
        conditions.append(
            "(u.primary_client_id = ANY(%(ids)s::uuid[]) OR EXISTS "
            "(SELECT 1 FROM user_clients uc WHERE uc.user_id = u.id AND uc.client_id = ANY(%(ids)s::uuid[])))"
        )

    if role and role != "ALL":
        conditions.append("u.role = %(role)s")
        params["role"] = role
    if status and status != "ALL":
        conditions.append("u.status = %(status)s")
        params["status"] = status
    if search:
        conditions.append(
            "(u.full_name ILIKE %(q)s OR u.email ILIKE %(q)s OR u.matricule ILIKE %(q)s "
            "OR u.job_title ILIKE %(q)s OR u.department ILIKE %(q)s)"
        )
        params["q"] = f"%{search.strip()}%"

    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) AS n FROM ({USER_COLUMNS}{where}) x", params)
        total = cur.fetchone()["n"]
        params.update({"limit": page_size, "offset": (page - 1) * page_size})
        cur.execute(
            f"{USER_COLUMNS}{where} ORDER BY u.full_name LIMIT %(limit)s OFFSET %(offset)s",
            params,
        )
        rows = cur.fetchall()

    role_counts: dict = {}
    with conn.cursor() as cur:
        if user["role"] != "user":
            cur.execute(
                f"""
                SELECT x.role, count(*) AS n FROM ({USER_COLUMNS}{where.replace(' LIMIT', ' LIMIT')}) x
                GROUP BY x.role
                """,
                {k: v for k, v in params.items() if k not in ("limit", "offset")},
            )
            role_counts = {r["role"]: r["n"] for r in cur.fetchall()}

    return {
        "items": [_serialize(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "role_counts": role_counts,
    }


def _fetch_user(conn, user_id: str) -> dict:
    with conn.cursor() as cur:
        cur.execute(f"{USER_COLUMNS} WHERE u.id = %s", (user_id,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    return row


def _check_manage(user: dict, target: dict | None = None) -> None:
    require_staff(user)
    if user["role"] == "manager" and target and target["role"] == "admin":
        raise HTTPException(status_code=403, detail="Un Gestionnaire ne peut pas modifier un compte Admin.")


@router.get("/{user_id}", summary="Fiche utilisateur")
def get_user(user_id: str, user=Depends(get_current_user), conn=Depends(get_db)):
    target = _fetch_user(conn, user_id)
    if user["role"] == "user" and str(target["id"]) != str(user["id"]):
        raise HTTPException(status_code=403, detail="Accès limité à votre propre fiche.")
    if user["role"] != "admin":
        ensure_client_access(conn, user, target["primary_client_id"] or (target["client_ids"] or ["00000000-0000-0000-0000-000000000000"])[0])
    return _serialize(target)


@router.get("/{user_id}/profile", summary="Profil complet : poste, licences, demandes")
def user_profile(user_id: str, user=Depends(get_current_user), conn=Depends(get_db)):
    target = _fetch_user(conn, user_id)
    if user["role"] == "user" and str(target["id"]) != str(user["id"]):
        raise HTTPException(status_code=403, detail="Accès limité à votre propre fiche.")
    if user["role"] != "admin" and target["primary_client_id"]:
        ensure_client_access(conn, user, target["primary_client_id"])

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT a.id::text, a.hostname, a.serial_number, a.model, a.type, a.status,
                   a.warranty_end, a.last_checkin_at
              FROM assets a WHERE a.assigned_user_id = %s ORDER BY a.hostname
            """,
            (user_id,),
        )
        assets = cur.fetchall()
        cur.execute(
            """
            SELECT s.id::text, s.vendor, s.label, s.renewal_date, ul.assigned_at
              FROM user_licenses ul JOIN subscriptions s ON s.id = ul.subscription_id
             WHERE ul.user_id = %s ORDER BY s.label
            """,
            (user_id,),
        )
        licenses = cur.fetchall()
        cur.execute(
            """
            SELECT r.id::text, r.ref, r.type, r.status, r.subject, r.created_at
              FROM requests r WHERE r.created_by = %s ORDER BY r.created_at DESC LIMIT 20
            """,
            (user_id,),
        )
        requests = cur.fetchall()

    return {
        "user": _serialize(target),
        "assets": assets,
        "licenses": licenses,
        "requests": requests,
    }


@router.post("", summary="Créer un utilisateur", status_code=201)
def create_user(payload: UserCreateIn, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    _check_manage(user)
    if user["role"] == "manager" and payload.role == "admin":
        raise HTTPException(status_code=403, detail="Un Gestionnaire ne peut pas créer un compte Admin.")

    email = payload.email.lower().strip()
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM users WHERE email = %s", (email,))
        if cur.fetchone():
            raise HTTPException(status_code=409, detail="Cette adresse e-mail est déjà utilisée.")

    client_ids = [str(x) for x in payload.client_ids]
    if payload.primary_client_id:
        client_ids.append(str(payload.primary_client_id))
        ensure_client_access(conn, user, payload.primary_client_id)
    client_ids = list(dict.fromkeys(client_ids))

    if payload.role != "admin" and not payload.primary_client_id:
        raise HTTPException(status_code=422, detail="Un profil non Admin doit être rattaché à un client principal.")
    if user["role"] != "admin":
        for cid in client_ids:
            ensure_client_access(conn, user, cid)

    temp_password = None
    if payload.password:
        validate_password_strength(payload.password)
        password_hash = hash_password(payload.password)
        status = payload.status
    else:
        temp_password = _next_temp_password()
        password_hash = hash_password(temp_password)
        status = "pending" if payload.status == "active" else payload.status

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO users (email, full_name, password_hash, role, status, primary_client_id,
                               job_title, department, manager_name, phone, matricule)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            RETURNING id::text
            """,
            (email, payload.full_name, password_hash, payload.role, status, payload.primary_client_id,
             payload.job_title, payload.department, payload.manager_name, payload.phone, payload.matricule),
        )
        user_id = cur.fetchone()["id"]
        for cid in client_ids:
            cur.execute(
                "INSERT INTO user_clients (user_id, client_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (user_id, cid),
            )

    audit(conn, action="user.create", user=user, client_id=payload.primary_client_id,
          resource_type="user", resource_id=user_id,
          details={"email": email, "role": payload.role}, request=request)
    result = _serialize(_fetch_user(conn, user_id))
    if temp_password:
        result["temporary_password"] = temp_password
    return result


@router.patch("/{user_id}", summary="Modifier un utilisateur")
def update_user(user_id: str, payload: UserUpdateIn, request: Request,
                user=Depends(get_current_user), conn=Depends(get_db)):
    target = _fetch_user(conn, user_id)
    _check_manage(user, target)
    if str(target["id"]) == str(user["id"]) and payload.role and payload.role != user["role"]:
        raise HTTPException(status_code=403, detail="Vous ne pouvez pas modifier votre propre rôle.")

    data = payload.model_dump(exclude_unset=True)
    if user["role"] == "manager":
        if data.get("role") == "admin":
            raise HTTPException(status_code=403, detail="Un Gestionnaire ne peut pas attribuer le profil Admin.")
        if target["role"] == "admin":
            raise HTTPException(status_code=403, detail="Un Gestionnaire ne peut pas modifier un compte Admin.")
        if data.get("primary_client_id"):
            ensure_client_access(conn, user, data["primary_client_id"])

    if "email" in data and data["email"]:
        data["email"] = data["email"].lower().strip()
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM users WHERE email = %s AND id <> %s", (data["email"], user_id))
            if cur.fetchone():
                raise HTTPException(status_code=409, detail="Cette adresse e-mail est déjà utilisée.")

    client_ids = data.pop("client_ids", None)
    fields = [k for k in data if k != "client_ids"]
    if fields:
        set_clause = ", ".join(f"{f} = %s" for f in fields)
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE users SET {set_clause} WHERE id = %s",
                (*[data[f] for f in fields], user_id),
            )
    if client_ids is not None:
        for cid in client_ids:
            ensure_client_access(conn, user, cid)
        with conn.cursor() as cur:
            cur.execute("DELETE FROM user_clients WHERE user_id = %s", (user_id,))
            for cid in client_ids:
                cur.execute(
                    "INSERT INTO user_clients (user_id, client_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (user_id, cid),
                )

    audit(conn, action="user.update", user=user, client_id=target["primary_client_id"],
          resource_type="user", resource_id=user_id,
          details={"changes": {k: str(v) for k, v in data.items()}}, request=request)
    return _serialize(_fetch_user(conn, user_id))


@router.post("/{user_id}/reset-password", summary="Réinitialiser le mot de passe (mot de passe temporaire)")
def reset_password(user_id: str, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    target = _fetch_user(conn, user_id)
    _check_manage(user, target)
    if user["role"] != "admin" and target["primary_client_id"]:
        ensure_client_access(conn, user, target["primary_client_id"])
    temp = _next_temp_password()
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE users SET password_hash = %s, status = 'pending', failed_logins = 0, locked_until = NULL WHERE id = %s",
            (hash_password(temp), user_id),
        )
    audit(conn, action="user.password_reset", user=user, client_id=target["primary_client_id"],
          resource_type="user", resource_id=user_id, request=request)
    return {"ok": True, "temporary_password": temp}


@router.delete("/{user_id}", summary="Archiver un utilisateur")
def archive_user(user_id: str, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    target = _fetch_user(conn, user_id)
    _check_manage(user, target)
    if str(target["id"]) == str(user["id"]):
        raise HTTPException(status_code=400, detail="Vous ne pouvez pas archiver votre propre compte.")
    if user["role"] != "admin" and target["primary_client_id"]:
        ensure_client_access(conn, user, target["primary_client_id"])
    with conn.cursor() as cur:
        cur.execute("UPDATE users SET status = 'archived' WHERE id = %s", (user_id,))
        cur.execute("UPDATE assets SET assigned_user_id = NULL, status = 'in_stock' WHERE assigned_user_id = %s", (user_id,))
    audit(conn, action="user.archive", user=user, client_id=target["primary_client_id"],
          resource_type="user", resource_id=user_id, details={"email": target["email"]}, request=request)
    return {"ok": True}
