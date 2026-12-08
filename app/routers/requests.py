"""Formulaires & workflows : onboarding, demande spécifique, offboarding."""
from __future__ import annotations

import os
import re
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb

from .. import config
from ..db import get_db
from ..schemas import RequestAdminUpdateIn, RequestCommentIn, RequestCreateIn, RequestStatusIn
from ..security import (
    audit,
    ensure_client_access,
    get_current_user,
    has_perm,
    require_admin,
    require_perm,
    require_staff,
    resolve_scope,
)
from ..webhooks import enqueue_request_event

router = APIRouter(prefix="/requests", tags=["Formulaires & Demandes"])

TRANSITIONS = {
    "submitted": {"in_progress", "waiting_client", "cancelled"},
    "in_progress": {"waiting_client", "closed", "cancelled"},
    "waiting_client": {"in_progress", "closed", "cancelled"},
    "closed": {"in_progress"},
    "cancelled": {"submitted", "in_progress"},
}


def _serialize(row: dict) -> dict:
    data = dict(row)
    data["type_label"] = config.REQUEST_TYPE_LABELS.get(data["type"], data["type"])
    data["status_label"] = config.REQUEST_STATUS_LABELS.get(data["status"], data["status"])
    return data


def _fetch_request(conn, request_id: str) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM v_requests WHERE id = %s", (request_id,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Demande introuvable.")
    return row


def _check_view(conn, user: dict, row: dict) -> None:
    if user["role"] == "user":
        if str(row.get("created_by")) != str(user["id"]) or row["type"] != "specific":
            raise HTTPException(status_code=403, detail="Accès limité à vos propres demandes.")
    else:
        ensure_client_access(conn, user, row["client_id"])


def _request_detail(conn, request_id: str) -> dict:
    row = _fetch_request(conn, request_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT e.id, e.status_from, e.status_to, e.comment, e.actor_email, e.created_at,
                   u.full_name AS actor_name
              FROM request_events e LEFT JOIN users u ON u.id = e.actor_id
             WHERE e.request_id = %s ORDER BY e.created_at
            """,
            (request_id,),
        )
        events = cur.fetchall()
        cur.execute(
            """
            SELECT a.id::text, a.filename, a.mime_type, a.size_bytes, a.created_at
              FROM request_attachments a WHERE a.request_id = %s ORDER BY a.created_at
            """,
            (request_id,),
        )
        attachments = cur.fetchall()
        cur.execute(
            """
            SELECT t.id::text, t.full_name, t.email, t.job_title, t.department
              FROM users t WHERE t.id = %s
            """,
            (row.get("target_user_id"),),
        )
        target = cur.fetchone()
    detail = _serialize(row)
    detail["events"] = events
    detail["attachments"] = attachments
    detail["target_user"] = target
    return detail


@router.get("", summary="Lister les demandes du périmètre")
def list_requests(
    client_id: str | None = None,
    type: str | None = None,
    status: str | None = None,
    search: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    user=Depends(get_current_user),
    conn=Depends(get_db),
):
    ids = resolve_scope(conn, user, client_id)
    conditions = ["r.client_id = ANY(%(ids)s::uuid[])"]
    params: dict = {"ids": ids, "me": str(user["id"])}
    if user["role"] == "user":
        conditions.append("r.created_by = %(me)s::uuid AND r.type = 'specific'")
    if type and type != "ALL":
        conditions.append("r.type = %(type)s")
        params["type"] = type
    if status and status != "ALL":
        conditions.append("r.status = %(status)s")
        params["status"] = status
    if search:
        conditions.append("(r.ref ILIKE %(q)s OR r.subject ILIKE %(q)s OR r.description ILIKE %(q)s)")
        params["q"] = f"%{search.strip()}%"

    where = " WHERE " + " AND ".join(conditions)
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) AS n FROM v_requests r{where}", params)
        total = cur.fetchone()["n"]
        params.update({"limit": page_size, "offset": (page - 1) * page_size})
        cur.execute(f"SELECT r.* FROM v_requests r{where} ORDER BY r.created_at DESC LIMIT %(limit)s OFFSET %(offset)s", params)
        rows = cur.fetchall()
    return {"items": [_serialize(r) for r in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/{request_id}", summary="Détail d'une demande (workflow, pièces jointes)")
def get_request(request_id: str, user=Depends(get_current_user), conn=Depends(get_db)):
    row = _fetch_request(conn, request_id)
    _check_view(conn, user, row)
    return _request_detail(conn, request_id)


def _validate_and_build(conn, user: dict, payload: RequestCreateIn) -> tuple[str, str, str, dict, str | None, str | None]:
    """Retourne (client_id, type, subject, payload, target_user_id, target_asset_id)."""
    payload_dict = dict(payload.payload or {})

    if payload.client_id:
        client_id = payload.client_id
    elif user.get("primary_client_id"):
        client_id = str(user["primary_client_id"])
    else:
        raise HTTPException(status_code=422, detail="Client requis pour créer une demande.")

    if user["role"] == "user":
        client_id = str(user["primary_client_id"])
        if payload.type != "specific":
            raise HTTPException(status_code=403, detail="Le profil User ne peut créer que des demandes spécifiques.")
    else:
        ensure_client_access(conn, user, client_id)

    target_user_id = payload.target_user_id or payload_dict.get("user_id")
    target_asset_id = payload.target_asset_id or payload_dict.get("asset_id")

    if target_user_id:
        with conn.cursor() as cur:
            cur.execute("SELECT id, full_name, email, primary_client_id, job_title, department FROM users WHERE id = %s",
                        (target_user_id,))
            target_user = cur.fetchone()
        if not target_user or str(target_user["primary_client_id"]) != str(client_id):
            raise HTTPException(status_code=422, detail="L'utilisateur ciblé n'appartient pas à ce client.")
    else:
        target_user = None

    if target_asset_id:
        with conn.cursor() as cur:
            cur.execute("SELECT id, hostname, serial_number, client_id FROM assets WHERE id = %s", (target_asset_id,))
            target_asset = cur.fetchone()
        if not target_asset or str(target_asset["client_id"]) != str(client_id):
            raise HTTPException(status_code=422, detail="L'équipement ciblé n'appartient pas à ce client.")
        payload_dict.setdefault("asset_label", f"{target_asset['hostname']} ({target_asset['serial_number']})")

    if payload.type == "onboarding":
        full_name = (payload_dict.get("full_name") or payload.subject or "").strip()
        arrival = payload_dict.get("arrival_date")
        if not full_name:
            raise HTTPException(status_code=422, detail="Le nom du collaborateur est obligatoire.")
        if not arrival:
            raise HTTPException(status_code=422, detail="La date d'arrivée est obligatoire.")
        email = payload_dict.get("email")
        if email and "@" not in str(email):
            raise HTTPException(status_code=422, detail="Adresse e-mail du collaborateur invalide.")
        subject = f"Onboarding — {full_name}"
        description = payload.description or payload_dict.get("notes") or ""

    elif payload.type == "specific":
        subject = (payload.subject or payload_dict.get("object") or "").strip()
        description = payload.description or payload_dict.get("description") or ""
        if not subject:
            raise HTTPException(status_code=422, detail="L'objet de la demande est obligatoire.")
        if not description:
            raise HTTPException(status_code=422, detail="La description détaillée est obligatoire.")

    else:  # offboarding
        if not target_user:
            raise HTTPException(status_code=422, detail="L'utilisateur à offboarder est obligatoire.")
        effective_date = payload_dict.get("effective_date")
        if not effective_date:
            raise HTTPException(status_code=422, detail="La date effective de départ est obligatoire.")
        payload_dict.update({
            "full_name": target_user["full_name"],
            "email": target_user["email"],
            "job_title": target_user.get("job_title"),
            "department": target_user.get("department"),
        })
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT a.hostname, a.serial_number, a.model FROM assets a
                 WHERE a.assigned_user_id = %s ORDER BY a.hostname
                """,
                (target_user["id"],),
            )
            payload_dict["assigned_assets"] = cur.fetchall()
            cur.execute(
                """
                SELECT s.label FROM user_licenses ul JOIN subscriptions s ON s.id = ul.subscription_id
                 WHERE ul.user_id = %s ORDER BY s.label
                """,
                (target_user["id"],),
            )
            payload_dict["active_licenses"] = [r["label"] for r in cur.fetchall()]
        subject = f"Offboarding — {target_user['full_name']}"
        description = payload.description or payload_dict.get("notes") or ""

    return client_id, payload.type, subject, payload_dict, target_user_id, target_asset_id


@router.post("", summary="Créer une demande (formulaire)", status_code=201)
def create_request(payload: RequestCreateIn, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    if user["role"] == "viewer":
        raise HTTPException(status_code=403, detail="Votre profil ne permet pas de soumettre une demande.")
    if user["role"] == "user":
        require_perm(user, "requests.create_specific")

    client_id, type_, subject, payload_dict, target_user_id, target_asset_id = _validate_and_build(conn, user, payload)

    priority = payload.priority
    if payload_dict.get("priority") in ("low", "normal", "high"):
        priority = payload_dict["priority"]

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO requests (client_id, type, status, priority, subject, description, payload,
                                  target_user_id, target_asset_id, created_by)
            VALUES (%s,%s,'submitted',%s,%s,%s,%s,%s,%s,%s)
            RETURNING id::text, ref
            """,
            (client_id, type_, priority, subject, payload.description or payload_dict.get("description"),
             Jsonb(payload_dict), target_user_id, target_asset_id, user["id"]),
        )
        created = cur.fetchone()
        cur.execute(
            """
            INSERT INTO request_events (request_id, status_from, status_to, comment, actor_id, actor_email)
            VALUES (%s, NULL, 'submitted', %s, %s, %s)
            """,
            (created["id"], "Demande créée via le portail", user["id"], user["email"]),
        )

    webhook_count = enqueue_request_event(conn, created["id"], "request.created")
    audit(conn, action="request.create", user=user, client_id=client_id,
          resource_type="request", resource_id=created["id"],
          details={"ref": created["ref"], "type": type_, "webhooks": webhook_count}, request=request)

    detail = _request_detail(conn, created["id"])
    detail["webhook_deliveries"] = webhook_count
    return detail


@router.patch("/{request_id}/status", summary="Mettre à jour le statut (Admin / Gestionnaire)")
def update_status(request_id: str, payload: RequestStatusIn, request: Request,
                  user=Depends(get_current_user), conn=Depends(get_db)):
    require_perm(user, "requests.update")
    require_staff(user)
    row = _fetch_request(conn, request_id)
    ensure_client_access(conn, user, row["client_id"])
    if payload.status == row["status"]:
        raise HTTPException(status_code=400, detail="La demande est déjà dans ce statut.")
    allowed = TRANSITIONS.get(row["status"], set())
    if payload.status not in allowed:
        raise HTTPException(
            status_code=422,
            detail=f"Transition non autorisée : {config.REQUEST_STATUS_LABELS.get(row['status'])} → "
                   f"{config.REQUEST_STATUS_LABELS.get(payload.status)}.",
        )
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE requests SET status = %s, closed_at = CASE WHEN %s IN ('closed','cancelled') THEN now() ELSE NULL END WHERE id = %s",
            (payload.status, payload.status, request_id),
        )
        cur.execute(
            """
            INSERT INTO request_events (request_id, status_from, status_to, comment, actor_id, actor_email)
            VALUES (%s,%s,%s,%s,%s,%s)
            """,
            (request_id, row["status"], payload.status, payload.comment, user["id"], user["email"]),
        )
    enqueue_request_event(conn, request_id, "request.status_changed")
    audit(conn, action="request.status_changed", user=user, client_id=row["client_id"],
          resource_type="request", resource_id=request_id,
          details={"ref": row["ref"], "from": row["status"], "to": payload.status}, request=request)
    return _request_detail(conn, request_id)


@router.patch("/{request_id}", summary="Modifier manuellement une demande (Admin ESN)")
def admin_update_request(request_id: str, payload: RequestAdminUpdateIn, request: Request,
                         user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    row = _fetch_request(conn, request_id)
    ensure_client_access(conn, user, row["client_id"])
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return _request_detail(conn, request_id)
    set_clause = ", ".join(f"{k} = %s" for k in data)
    with conn.cursor() as cur:
        cur.execute(
            f"UPDATE requests SET {set_clause}, updated_at = now() WHERE id = %s",
            (*data.values(), request_id),
        )
    audit(conn, action="request.admin_update", user=user, client_id=row["client_id"],
          resource_type="request", resource_id=request_id,
          details={"ref": row["ref"], "fields": sorted(data.keys())}, request=request)
    return _request_detail(conn, request_id)


@router.post("/{request_id}/comments", summary="Ajouter un commentaire au fil de la demande")
def add_comment(request_id: str, payload: RequestCommentIn, request: Request,
                user=Depends(get_current_user), conn=Depends(get_db)):
    row = _fetch_request(conn, request_id)
    _check_view(conn, user, row)
    if user["role"] == "viewer":
        raise HTTPException(status_code=403, detail="Profil lecture seule : commentaire impossible.")
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO request_events (request_id, status_from, status_to, comment, actor_id, actor_email)
            VALUES (%s,%s,%s,%s,%s,%s)
            """,
            (request_id, row["status"], row["status"], payload.comment, user["id"], user["email"]),
        )
    audit(conn, action="request.comment", user=user, client_id=row["client_id"],
          resource_type="request", resource_id=request_id, details={"ref": row["ref"]}, request=request)
    return _request_detail(conn, request_id)


@router.post("/{request_id}/attachments", summary="Ajouter une pièce jointe", status_code=201)
def upload_attachment(request_id: str, request: Request, file: UploadFile = File(...),
                      user=Depends(get_current_user), conn=Depends(get_db)):
    row = _fetch_request(conn, request_id)
    _check_view(conn, user, row)
    if user["role"] == "viewer":
        raise HTTPException(status_code=403, detail="Profil lecture seule : ajout de pièce jointe impossible.")

    original = os.path.basename(file.filename or "piece-jointe")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", original)[:120] or "piece-jointe"
    stored_name = f"{uuid.uuid4().hex}_{safe_name}"
    target = Path(config.UPLOAD_DIR) / stored_name
    size = 0
    try:
        with target.open("wb") as out:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > config.MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Fichier trop volumineux (10 Mo maximum).")
                out.write(chunk)
    except HTTPException:
        target.unlink(missing_ok=True)
        raise

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO request_attachments (request_id, filename, stored_name, mime_type, size_bytes, uploaded_by)
            VALUES (%s,%s,%s,%s,%s,%s) RETURNING id::text, created_at
            """,
            (request_id, original, stored_name, file.content_type, size, user["id"]),
        )
        att = cur.fetchone()
    audit(conn, action="request.attachment_added", user=user, client_id=row["client_id"],
          resource_type="request", resource_id=request_id,
          details={"filename": original, "size": size}, request=request)
    return {"id": att["id"], "filename": original, "size_bytes": size, "created_at": att["created_at"]}


@router.get("/{request_id}/attachments/{attachment_id}", summary="Télécharger une pièce jointe")
def download_attachment(request_id: str, attachment_id: str,
                        user=Depends(get_current_user), conn=Depends(get_db)):
    row = _fetch_request(conn, request_id)
    _check_view(conn, user, row)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT filename, stored_name, mime_type FROM request_attachments WHERE id = %s AND request_id = %s",
            (attachment_id, request_id),
        )
        att = cur.fetchone()
    if not att:
        raise HTTPException(status_code=404, detail="Pièce jointe introuvable.")
    path = Path(config.UPLOAD_DIR) / att["stored_name"]
    if not path.exists():
        raise HTTPException(status_code=410, detail="Fichier indisponible sur le stockage.")
    return FileResponse(path, media_type=att["mime_type"] or "application/octet-stream", filename=att["filename"])
