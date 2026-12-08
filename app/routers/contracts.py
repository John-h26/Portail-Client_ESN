"""Abonnements logiciels, services managés et contrats de support."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import config
from ..db import get_db
from ..schemas import (
    ContractCreateIn,
    ContractUpdateIn,
    ServiceCreateIn,
    ServiceUpdateIn,
    SubscriptionCreateIn,
    SubscriptionUpdateIn,
)
from ..security import audit, ensure_client_access, get_current_user, require_admin, require_perm, resolve_scope

router = APIRouter(prefix="", tags=["Abonnements & Contrats"])


def _forbid_user(user: dict) -> None:
    require_perm(user, "contracts.read")


@router.get("/subscriptions", summary="Abonnements logiciels (SaaS / Microsoft 365)")
def list_subscriptions(client_id: str | None = None, user=Depends(get_current_user), conn=Depends(get_db)):
    _forbid_user(user)
    ids = resolve_scope(conn, user, client_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.id::text, s.vendor, s.label, s.quantity_subscribed, s.quantity_assigned,
                   s.renewal_date, s.status, c.id::text AS client_id, c.code AS client_code,
                   c.name AS client_name,
                   ROUND(100.0 * s.quantity_assigned / NULLIF(s.quantity_subscribed, 0), 1) AS usage_pct
              FROM subscriptions s JOIN clients c ON c.id = s.client_id
             WHERE s.client_id = ANY(%s::uuid[])
             ORDER BY c.name, s.label
            """,
            (ids,),
        )
        return cur.fetchall()


@router.post("/subscriptions", summary="Créer un abonnement (Admin ESN)", status_code=201)
def create_subscription(payload: SubscriptionCreateIn, request: Request,
                        user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    ensure_client_access(conn, user, payload.client_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO subscriptions (client_id, vendor, label, quantity_subscribed, quantity_assigned, renewal_date, status)
            VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id::text
            """,
            (payload.client_id, payload.vendor, payload.label, payload.quantity_subscribed,
             payload.quantity_assigned, payload.renewal_date, payload.status),
        )
        new_id = cur.fetchone()["id"]
    audit(conn, action="subscription.create", user=user, client_id=payload.client_id,
          resource_type="subscription", resource_id=new_id, request=request)
    return {"id": new_id}


@router.patch("/subscriptions/{subscription_id}", summary="Modifier un abonnement (Admin ESN)")
def update_subscription(subscription_id: str, payload: SubscriptionUpdateIn, request: Request,
                        user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return {"ok": True}
    with conn.cursor() as cur:
        cur.execute("SELECT client_id FROM subscriptions WHERE id = %s", (subscription_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Abonnement introuvable.")
        set_clause = ", ".join(f"{k} = %s" for k in data)
        cur.execute(f"UPDATE subscriptions SET {set_clause} WHERE id = %s", (*data.values(), subscription_id))
    audit(conn, action="subscription.update", user=user, client_id=row["client_id"],
          resource_type="subscription", resource_id=subscription_id, request=request)
    return {"ok": True}


@router.get("/contracts", summary="Contrats de support avec consommation")
def list_contracts(client_id: str | None = None, user=Depends(get_current_user), conn=Depends(get_db)):
    _forbid_user(user)
    ids = resolve_scope(conn, user, client_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT sc.id::text, sc.ref, sc.label, sc.contract_type, sc.starts_on, sc.ends_on,
                   sc.notice_days, sc.included_quantity, sc.consumed_quantity, sc.unit, sc.status,
                   sc.remaining_quantity, sc.consumption_pct,
                   c.id::text AS client_id, c.code AS client_code, c.name AS client_name,
                   (sc.ends_on - current_date) AS days_to_end
              FROM v_contracts sc
              JOIN clients c ON c.id = sc.client_id
             WHERE sc.client_id = ANY(%s::uuid[])
             ORDER BY sc.ends_on NULLS LAST, c.name
            """,
            (ids,),
        )
        rows = cur.fetchall()
    for row in rows:
        row["contract_type_label"] = config.CONTRACT_TYPE_LABELS.get(row["contract_type"], row["contract_type"])
    return rows


@router.post("/contracts", summary="Créer un contrat (Admin ESN)", status_code=201)
def create_contract(payload: ContractCreateIn, request: Request,
                    user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    ensure_client_access(conn, user, payload.client_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO support_contracts (client_id, ref, label, contract_type, starts_on, ends_on,
                                           notice_days, included_quantity, consumed_quantity, unit, status)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id::text
            """,
            (payload.client_id, payload.ref, payload.label, payload.contract_type, payload.starts_on,
             payload.ends_on, payload.notice_days, payload.included_quantity, payload.consumed_quantity,
             payload.unit, payload.status),
        )
        new_id = cur.fetchone()["id"]
    audit(conn, action="contract.create", user=user, client_id=payload.client_id,
          resource_type="contract", resource_id=new_id, details={"ref": payload.ref}, request=request)
    return {"id": new_id}


@router.patch("/contracts/{contract_id}", summary="Modifier un contrat (Admin ESN)")
def update_contract(contract_id: str, payload: ContractUpdateIn, request: Request,
                    user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return {"ok": True}
    with conn.cursor() as cur:
        cur.execute("SELECT client_id, ref FROM support_contracts WHERE id = %s", (contract_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Contrat introuvable.")
        set_clause = ", ".join(f"{k} = %s" for k in data)
        cur.execute(f"UPDATE support_contracts SET {set_clause} WHERE id = %s", (*data.values(), contract_id))
    audit(conn, action="contract.update", user=user, client_id=row["client_id"],
          resource_type="contract", resource_id=contract_id,
          details={"ref": row["ref"], "changes": {k: str(v) for k, v in data.items()}}, request=request)
    return {"ok": True}


@router.get("/services", summary="Services managés")
def list_services(client_id: str | None = None, user=Depends(get_current_user), conn=Depends(get_db)):
    _forbid_user(user)
    ids = resolve_scope(conn, user, client_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT m.id::text, m.name, m.scope, m.sla, m.status,
                   c.id::text AS client_id, c.code AS client_code, c.name AS client_name
              FROM managed_services m JOIN clients c ON c.id = m.client_id
             WHERE m.client_id = ANY(%s::uuid[])
             ORDER BY c.name, m.name
            """,
            (ids,),
        )
        return cur.fetchall()


@router.post("/services", summary="Créer un service managé (Admin ESN)", status_code=201)
def create_service(payload: ServiceCreateIn, request: Request,
                   user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    ensure_client_access(conn, user, payload.client_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO managed_services (client_id, name, scope, sla, status)
            VALUES (%s,%s,%s,%s,%s) RETURNING id::text
            """,
            (payload.client_id, payload.name, payload.scope, payload.sla, payload.status),
        )
        new_id = cur.fetchone()["id"]
    audit(conn, action="service.create", user=user, client_id=payload.client_id,
          resource_type="service", resource_id=new_id, request=request)
    return {"id": new_id}


@router.patch("/services/{service_id}", summary="Modifier un service managé (Admin ESN)")
def update_service(service_id: str, payload: ServiceUpdateIn, request: Request,
                   user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return {"ok": True}
    with conn.cursor() as cur:
        cur.execute("SELECT client_id FROM managed_services WHERE id = %s", (service_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Service managé introuvable.")
        set_clause = ", ".join(f"{k} = %s" for k in data)
        cur.execute(
            f"UPDATE managed_services SET {set_clause}, updated_at = now() WHERE id = %s",
            (*data.values(), service_id),
        )
    audit(conn, action="service.update", user=user, client_id=row["client_id"],
          resource_type="service", resource_id=service_id, request=request)
    return {"ok": True}
