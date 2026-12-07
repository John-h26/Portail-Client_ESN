"""Tableau de bord : KPI, demandes récentes, alertes contrats, activité."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from .. import config
from ..db import get_db
from ..security import get_current_user, resolve_scope

router = APIRouter(prefix="/dashboard", tags=["Tableau de bord"])


@router.get("", summary="Synthèse du périmètre courant")
def dashboard(client_id: str | None = None, user=Depends(get_current_user), conn=Depends(get_db)):
    ids = resolve_scope(conn, user, client_id)
    params = {"ids": ids}
    is_user = user["role"] == "user"

    with conn.cursor() as cur:
        # ---------------- Parc ----------------
        asset_filter = " AND a.assigned_user_id = %(me)s" if is_user else ""
        cur.execute(
            f"""
            SELECT count(*) FILTER (WHERE a.status = 'in_service') AS active,
                   count(*) FILTER (WHERE a.status = 'in_stock') AS stock,
                   count(*) FILTER (WHERE a.status = 'in_repair') AS repair,
                   count(*) AS total
              FROM assets a
             WHERE a.client_id = ANY(%(ids)s::uuid[]){asset_filter}
            """,
            {**params, "me": str(user["id"])},
        )
        assets = cur.fetchone()

        # ---------------- Utilisateurs ----------------
        if is_user:
            users = {"active": 1, "total": 1}
        else:
            cur.execute(
                """
                SELECT count(DISTINCT u.id) FILTER (WHERE u.status = 'active') AS active,
                       count(DISTINCT u.id) AS total
                  FROM users u
                 WHERE u.role <> 'admin'
                   AND (
                     u.primary_client_id = ANY(%(ids)s::uuid[])
                     OR EXISTS (SELECT 1 FROM user_clients uc
                                 WHERE uc.user_id = u.id AND uc.client_id = ANY(%(ids)s::uuid[]))
                   )
                """,
                params,
            )
            users = cur.fetchone()

        # ---------------- Contrats / abonnements ----------------
        contracts = {"active": 0, "consumption": []}
        subscriptions = {"subscribed": 0, "assigned": 0}
        alerts: list[dict] = []
        if not is_user:
            cur.execute(
                """
                SELECT count(*) FILTER (WHERE status = 'active') AS active
                  FROM support_contracts WHERE client_id = ANY(%(ids)s::uuid[])
                """,
                params,
            )
            contracts["active"] = cur.fetchone()["active"]

            cur.execute(
                """
                SELECT sc.id::text, sc.ref, sc.label, sc.unit, sc.included_quantity,
                       sc.consumed_quantity, sc.ends_on, c.name AS client_name,
                       c.code AS client_code,
                       ROUND(100.0 * sc.consumed_quantity / NULLIF(sc.included_quantity, 0), 1) AS pct
                  FROM support_contracts sc JOIN clients c ON c.id = sc.client_id
                 WHERE sc.client_id = ANY(%(ids)s::uuid[]) AND sc.status <> 'ended'
                 ORDER BY pct DESC NULLS LAST LIMIT 5
                """,
                params,
            )
            contracts["consumption"] = cur.fetchall()

            cur.execute(
                """
                SELECT COALESCE(sum(quantity_subscribed),0) AS subscribed,
                       COALESCE(sum(quantity_assigned),0) AS assigned
                  FROM subscriptions WHERE client_id = ANY(%(ids)s::uuid[])
                """,
                params,
            )
            subscriptions = cur.fetchone()

            cur.execute(
                """
                SELECT 'contract' AS kind, sc.ref AS ref, sc.label AS label,
                       c.name AS client_name, sc.ends_on AS due_date,
                       ROUND(100.0 * sc.consumed_quantity / NULLIF(sc.included_quantity, 0), 1) AS pct
                  FROM support_contracts sc JOIN clients c ON c.id = sc.client_id
                 WHERE sc.client_id = ANY(%(ids)s::uuid[]) AND sc.status <> 'ended'
                   AND (sc.ends_on <= current_date + interval '60 days'
                        OR sc.consumed_quantity >= 0.8 * sc.included_quantity)
                 ORDER BY sc.ends_on NULLS LAST LIMIT 6
                """,
                params,
            )
            alerts.extend(cur.fetchall())

            cur.execute(
                """
                SELECT 'subscription' AS kind, s.id::text AS ref, s.label AS label,
                       c.name AS client_name, s.renewal_date AS due_date,
                       ROUND(100.0 * s.quantity_assigned / NULLIF(s.quantity_subscribed,0), 1) AS pct
                  FROM subscriptions s JOIN clients c ON c.id = s.client_id
                 WHERE s.client_id = ANY(%(ids)s::uuid[]) AND s.status <> 'ended'
                   AND s.renewal_date <= current_date + interval '90 days'
                 ORDER BY s.renewal_date NULLS LAST LIMIT 6
                """,
                params,
            )
            alerts.extend(cur.fetchall())

        # ---------------- Demandes ----------------
        req_filter = " AND r.created_by = %(me)s AND r.type = 'specific'" if is_user else ""
        cur.execute(
            f"""
            SELECT count(*) FILTER (WHERE r.status NOT IN ('closed','cancelled')) AS open,
                   count(*) AS total
              FROM requests r
             WHERE r.client_id = ANY(%(ids)s::uuid[]){req_filter}
            """,
            {**params, "me": str(user["id"])},
        )
        requests_kpi = cur.fetchone()

        cur.execute(
            f"""
            SELECT r.id::text, r.ref, r.type, r.subject, r.status, r.priority,
                   r.created_at, c.code AS client_code, c.name AS client_name
              FROM requests r JOIN clients c ON c.id = r.client_id
             WHERE r.client_id = ANY(%(ids)s::uuid[]){req_filter}
             ORDER BY r.created_at DESC LIMIT 6
            """,
            {**params, "me": str(user["id"])},
        )
        recent = cur.fetchall()

        # ---------------- Activité récente ----------------
        activity: list[dict] = []
        if user["role"] in ("admin", "manager"):
            cur.execute(
                """
                SELECT a.occurred_at, a.action, a.actor_email, a.resource_type,
                       a.resource_id, a.details, c.name AS client_name
                  FROM audit_log a LEFT JOIN clients c ON c.id = a.client_id
                 WHERE a.actor_type = 'user'
                   AND (a.client_id = ANY(%(ids)s::uuid[]) OR a.client_id IS NULL)
                 ORDER BY a.occurred_at DESC LIMIT 8
                """,
                params,
            )
            activity = cur.fetchall()

    return {
        "kpis": {
            "assets_active": assets["active"],
            "assets_total": assets["total"],
            "assets_stock": assets["stock"],
            "assets_repair": assets["repair"],
            "users_active": users["active"],
            "users_total": users["total"],
            "contracts_active": contracts["active"],
            "requests_open": requests_kpi["open"],
            "requests_total": requests_kpi["total"],
            "subscriptions_subscribed": subscriptions["subscribed"],
            "subscriptions_assigned": subscriptions["assigned"],
        },
        "recent_requests": recent,
        "contract_consumption": contracts["consumption"],
        "alerts": alerts,
        "activity": activity,
        "scope": {"client_ids": ids, "role": user["role"]},
    }
