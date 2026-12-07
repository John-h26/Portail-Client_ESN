"""Module Parc Informatique : inventaire, affectations, historique, exports."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .. import config
from ..db import get_db
from ..schemas import AssetAssignIn, AssetCreateIn, AssetUpdateIn
from ..security import (
    audit,
    ensure_client_access,
    get_current_user,
    require_admin,
    require_perm,
    resolve_scope,
)

router = APIRouter(prefix="/assets", tags=["Parc informatique"])


def _serialize(row: dict) -> dict:
    data = dict(row)
    data["type_label"] = config.ASSET_TYPE_LABELS.get(data.get("type"), data.get("type"))
    data["status_label"] = config.ASSET_STATUS_LABELS.get(data.get("status"), data.get("status"))
    warranty = data.get("warranty_end")
    if warranty:
        days = (warranty - date.today()).days
        data["warranty_state"] = "expired" if days < 0 else "soon" if days <= 90 else "ok"
        data["warranty_days"] = days
    else:
        data["warranty_state"] = "unknown"
        data["warranty_days"] = None
    return data


def _build_filters(user: dict, ids: list[str], search: str | None, type_: str | None,
                   status: str | None, warranty_before: str | None) -> tuple[str, dict]:
    conditions = ["a.client_id = ANY(%(ids)s::uuid[])"]
    params: dict = {"ids": ids}
    if user["role"] == "user":
        conditions.append("a.assigned_user_id = %(me)s::uuid")
        params["me"] = str(user["id"])
    if search:
        conditions.append(
            "(a.hostname ILIKE %(q)s OR a.model ILIKE %(q)s OR a.serial_number ILIKE %(q)s "
            "OR a.brand ILIKE %(q)s OR a.assigned_user_name ILIKE %(q)s)"
        )
        params["q"] = f"%{search.strip()}%"
    if type_ and type_ != "ALL":
        conditions.append("a.type = %(type)s")
        params["type"] = type_
    if status and status != "ALL":
        conditions.append("a.status = %(status)s")
        params["status"] = status
    if warranty_before:
        conditions.append("a.warranty_end <= %(warranty_before)s")
        params["warranty_before"] = warranty_before
    return " AND ".join(conditions), params


@router.get("", summary="Lister les équipements du périmètre")
def list_assets(
    client_id: str | None = None,
    search: str | None = None,
    type: str | None = None,
    status: str | None = None,
    warranty_before: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    user=Depends(get_current_user),
    conn=Depends(get_db),
):
    ids = resolve_scope(conn, user, client_id)
    where, params = _build_filters(user, ids, search, type, status, warranty_before)
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) AS n FROM v_assets a WHERE {where}", params)
        total = cur.fetchone()["n"]
        params.update({"limit": page_size, "offset": (page - 1) * page_size})
        cur.execute(
            f"SELECT a.* FROM v_assets a WHERE {where} ORDER BY a.client_name, a.hostname NULLS LAST LIMIT %(limit)s OFFSET %(offset)s",
            params,
        )
        rows = cur.fetchall()
    return {
        "items": [_serialize(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/options", summary="Valeurs de filtres (types, statuts)")
def asset_options():
    return {
        "types": [{"value": k, "label": v} for k, v in config.ASSET_TYPE_LABELS.items()],
        "statuses": [{"value": k, "label": v} for k, v in config.ASSET_STATUS_LABELS.items()],
    }


@router.get("/export.csv", summary="Export CSV du parc filtré")
def export_csv(
    client_id: str | None = None,
    search: str | None = None,
    type: str | None = None,
    status: str | None = None,
    warranty_before: str | None = None,
    user=Depends(get_current_user),
    conn=Depends(get_db),
):
    require_perm(user, "exports.read")
    ids = resolve_scope(conn, user, client_id)
    where, params = _build_filters(user, ids, search, type, status, warranty_before)
    with conn.cursor() as cur:
        cur.execute(f"SELECT a.* FROM v_assets a WHERE {where} ORDER BY a.hostname NULLS LAST", params)
        rows = cur.fetchall()
    buffer = io.StringIO()
    buffer.write("\ufeff")
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["Hôte", "Client", "Type", "Marque", "Modèle", "N° série", "Système",
                     "Utilisateur", "E-mail utilisateur", "Fin garantie", "Statut", "Dernier checkin"])
    for r in rows:
        writer.writerow([
            r["hostname"], r["client_name"], config.ASSET_TYPE_LABELS.get(r["type"], r["type"]),
            r["brand"], r["model"], r["serial_number"], r["os"],
            r["assigned_user_name"], r["assigned_user_email"],
            r["warranty_end"].strftime("%d/%m/%Y") if r["warranty_end"] else "",
            config.ASSET_STATUS_LABELS.get(r["status"], r["status"]),
            r["last_checkin_at"].strftime("%d/%m/%Y %H:%M") if r["last_checkin_at"] else "",
        ])
    filename = f"parc_informatique_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export.xlsx", summary="Export Excel du parc filtré")
def export_xlsx(
    client_id: str | None = None,
    search: str | None = None,
    type: str | None = None,
    status: str | None = None,
    warranty_before: str | None = None,
    user=Depends(get_current_user),
    conn=Depends(get_db),
):
    require_perm(user, "exports.read")
    ids = resolve_scope(conn, user, client_id)
    where, params = _build_filters(user, ids, search, type, status, warranty_before)
    with conn.cursor() as cur:
        cur.execute(f"SELECT a.* FROM v_assets a WHERE {where} ORDER BY a.hostname NULLS LAST", params)
        rows = cur.fetchall()

    wb = Workbook()
    ws = wb.active
    ws.title = "Parc informatique"
    headers = ["Hôte", "Client", "Type", "Marque", "Modèle", "N° série", "Système",
               "Utilisateur", "E-mail", "Fin garantie", "Statut", "Dernier checkin"]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2563EB")
    for r in rows:
        ws.append([
            r["hostname"], r["client_name"], config.ASSET_TYPE_LABELS.get(r["type"], r["type"]),
            r["brand"], r["model"], r["serial_number"], r["os"],
            r["assigned_user_name"], r["assigned_user_email"],
            r["warranty_end"], config.ASSET_STATUS_LABELS.get(r["status"], r["status"]),
            r["last_checkin_at"].strftime("%d/%m/%Y %H:%M") if r["last_checkin_at"] else "",
        ])
    widths = [18, 20, 14, 14, 26, 18, 18, 22, 28, 14, 14, 18]
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + idx)].width = width
    ws.freeze_panes = "A2"
    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    filename = f"parc_informatique_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
    return Response(
        content=stream.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _fetch_asset(conn, asset_id: str) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM v_assets WHERE id = %s", (asset_id,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Équipement introuvable.")
    return row


def _check_asset_access(user: dict, row: dict) -> None:
    if user["role"] == "user" and str(row.get("assigned_user_id")) != str(user["id"]):
        raise HTTPException(status_code=403, detail="Cet équipement n'est pas dans votre périmètre.")


@router.get("/{asset_id}", summary="Détail d'un équipement")
def get_asset(asset_id: str, user=Depends(get_current_user), conn=Depends(get_db)):
    row = _fetch_asset(conn, asset_id)
    ensure_client_access(conn, user, row["client_id"])
    _check_asset_access(user, row)
    return _serialize(row)


@router.get("/{asset_id}/movements", summary="Historique des mouvements d'un équipement")
def asset_movements(asset_id: str, user=Depends(get_current_user), conn=Depends(get_db)):
    row = _fetch_asset(conn, asset_id)
    ensure_client_access(conn, user, row["client_id"])
    _check_asset_access(user, row)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT m.id, m.action, m.note, m.actor_email, m.occurred_at, u.full_name AS user_name
              FROM asset_movements m LEFT JOIN users u ON u.id = m.user_id
             WHERE m.asset_id = %s ORDER BY m.occurred_at DESC LIMIT 100
            """,
            (asset_id,),
        )
        return cur.fetchall()


@router.post("", summary="Créer un équipement (Admin / Gestionnaire)", status_code=201)
def create_asset(payload: AssetCreateIn, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    require_perm(user, "assets.write")
    ensure_client_access(conn, user, payload.client_id)

    assigned_id = None
    if payload.assigned_user_id:
        with conn.cursor() as cur:
            cur.execute("SELECT id, primary_client_id FROM users WHERE id = %s", (payload.assigned_user_id,))
            target = cur.fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Utilisateur affecté introuvable.")
        if str(target["primary_client_id"]) != str(payload.client_id):
            raise HTTPException(status_code=422, detail="L'utilisateur et l'équipement doivent appartenir au même client.")
        assigned_id = str(target["id"])

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO assets (client_id, serial_number, hostname, type, brand, model, os,
                                    purchase_date, warranty_end, status, assigned_user_id, last_checkin_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING id
                """,
                (payload.client_id, payload.serial_number, payload.hostname, payload.type, payload.brand,
                 payload.model, payload.os, payload.purchase_date, payload.warranty_end, payload.status,
                 assigned_id, payload.last_checkin_at),
            )
            asset_id = cur.fetchone()["id"]
    except Exception as exc:  # contrainte d'unicité
        if "assets_serial_unique" in str(exc) or "duplicate key" in str(exc):
            raise HTTPException(status_code=409, detail="Un équipement avec ce numéro de série existe déjà pour ce client.")
        raise

    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO asset_movements (asset_id, user_id, action, note, actor_email) VALUES (%s,%s,'created',%s,%s)",
            (asset_id, assigned_id, f"Création {payload.hostname or payload.serial_number}", user["email"]),
        )
    audit(conn, action="asset.create", user=user, client_id=payload.client_id,
          resource_type="asset", resource_id=str(asset_id),
          details={"serial": payload.serial_number, "hostname": payload.hostname}, request=request)
    return _serialize(_fetch_asset(conn, str(asset_id)))


@router.patch("/{asset_id}", summary="Modifier un équipement")
def update_asset(asset_id: str, payload: AssetUpdateIn, request: Request,
                 user=Depends(get_current_user), conn=Depends(get_db)):
    require_perm(user, "assets.write")
    before = _fetch_asset(conn, asset_id)
    ensure_client_access(conn, user, before["client_id"])
    data = payload.model_dump(exclude_unset=True)
    if user["role"] == "manager":
        forbidden = set(data) - {"status", "assigned_user_id"}
        if forbidden:
            raise HTTPException(
                status_code=403,
                detail="Le profil Gestionnaire ne peut modifier que le statut et l'affectation d'un équipement.",
            )
    if not data:
        return _serialize(before)

    if "assigned_user_id" in data and data["assigned_user_id"]:
        with conn.cursor() as cur:
            cur.execute("SELECT id, primary_client_id FROM users WHERE id = %s", (data["assigned_user_id"],))
            target = cur.fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
        if str(target["primary_client_id"]) != str(before["client_id"]):
            raise HTTPException(status_code=422, detail="L'utilisateur et l'équipement doivent appartenir au même client.")

    if "serial_number" in data and data["serial_number"] != before["serial_number"]:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM assets WHERE client_id = %s AND serial_number = %s AND id <> %s",
                (before["client_id"], data["serial_number"], asset_id),
            )
            if cur.fetchone():
                raise HTTPException(status_code=409, detail="Ce numéro de série est déjà utilisé pour ce client.")

    fields = [k for k in data.keys()]
    set_clause = ", ".join(f"{f} = %s" for f in fields)
    values = [data[f] for f in fields]
    with conn.cursor() as cur:
        cur.execute(f"UPDATE assets SET {set_clause} WHERE id = %s", (*values, asset_id))

    if "status" in data and data["status"] != before["status"]:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO asset_movements (asset_id, user_id, action, note, actor_email) VALUES (%s,%s,'status_changed',%s,%s)",
                (asset_id, before.get("assigned_user_id"),
                 f"{before['status']} → {data['status']}", user["email"]),
            )
    if "assigned_user_id" in data and str(data["assigned_user_id"]) != str(before.get("assigned_user_id")):
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO asset_movements (asset_id, user_id, action, note, actor_email) VALUES (%s,%s,'assigned',%s,%s)",
                (asset_id, data["assigned_user_id"], "Réaffectation", user["email"]),
            )

    audit(conn, action="asset.update", user=user, client_id=before["client_id"],
          resource_type="asset", resource_id=asset_id,
          details={"changes": {k: str(v) for k, v in data.items()}}, request=request)
    return _serialize(_fetch_asset(conn, asset_id))


@router.post("/{asset_id}/assign", summary="Affecter / désaffecter un équipement")
def assign_asset(asset_id: str, payload: AssetAssignIn, request: Request,
                 user=Depends(get_current_user), conn=Depends(get_db)):
    require_perm(user, "assets.write")
    before = _fetch_asset(conn, asset_id)
    ensure_client_access(conn, user, before["client_id"])

    target_id = payload.user_id
    target_name = None
    if target_id:
        with conn.cursor() as cur:
            cur.execute("SELECT id, full_name, primary_client_id FROM users WHERE id = %s", (target_id,))
            target = cur.fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
        if str(target["primary_client_id"]) != str(before["client_id"]):
            raise HTTPException(status_code=422, detail="Utilisateur hors du client de l'équipement.")
        target_name = target["full_name"]

    new_status = "in_service" if target_id else "in_stock"
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE assets SET assigned_user_id = %s, status = %s WHERE id = %s",
            (target_id, new_status, asset_id),
        )
        cur.execute(
            "INSERT INTO asset_movements (asset_id, user_id, action, note, actor_email) VALUES (%s,%s,%s,%s,%s)",
            (asset_id, target_id, "assigned" if target_id else "unassigned",
             payload.note or (f"Affecté à {target_name}" if target_id else "Remis en stock"), user["email"]),
        )
    audit(conn, action="asset.assign" if target_id else "asset.unassign", user=user, client_id=before["client_id"],
          resource_type="asset", resource_id=asset_id,
          details={"user_id": target_id, "user_name": target_name}, request=request)
    return _serialize(_fetch_asset(conn, asset_id))


@router.delete("/{asset_id}", summary="Supprimer un équipement (Admin ESN)")
def delete_asset(asset_id: str, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    before = _fetch_asset(conn, asset_id)
    ensure_client_access(conn, user, before["client_id"])
    with conn.cursor() as cur:
        cur.execute("DELETE FROM assets WHERE id = %s", (asset_id,))
    audit(conn, action="asset.delete", user=user, client_id=before["client_id"],
          resource_type="asset", resource_id=asset_id,
          details={"serial": before["serial_number"]}, request=request)
    return {"ok": True}
