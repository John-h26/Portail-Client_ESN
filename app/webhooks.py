"""Webhooks sortants vers le PSA (outbox transactionnelle + worker)."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.request

from psycopg.types.json import Jsonb

from . import config
from .db import db_connection

log = logging.getLogger("esn.webhooks")


def build_payload(conn, request_id: str, event: str) -> dict | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.id::text, r.ref, r.type, r.status, r.subject, r.priority, r.created_at,
                   c.code AS client_code, c.name AS client_name, c.id::text AS client_id,
                   u.email AS created_by_email, u.full_name AS created_by_name
              FROM requests r
              JOIN clients c ON c.id = r.client_id
              LEFT JOIN users u ON u.id = r.created_by
             WHERE r.id = %s
            """,
            (request_id,),
        )
        row = cur.fetchone()
    if not row:
        return None
    return {
        "event": event,
        "occurred_at": row["created_at"].isoformat() if row["created_at"] else None,
        "request": {
            "id": row["id"],
            "ref": row["ref"],
            "type": row["type"],
            "status": row["status"],
            "subject": row["subject"],
            "priority": row["priority"],
        },
        "client": {"code": row["client_code"], "name": row["client_name"]},
        "created_by": {"name": row["created_by_name"], "email": row["created_by_email"]},
    }


def enqueue_request_event(conn, request_id: str, event: str) -> int:
    """Insère une livraison par endpoint actif. Retourne le nombre de livraisons créées."""
    payload = build_payload(conn, request_id, event)
    if not payload:
        return 0
    with conn.cursor() as cur:
        cur.execute("SELECT client_id FROM requests WHERE id = %s", (request_id,))
        request = cur.fetchone()
        cur.execute(
            """
            SELECT id FROM webhook_endpoints
             WHERE is_active
               AND (client_id IS NULL OR client_id = %s)
            """,
            (request["client_id"],),
        )
        endpoints = cur.fetchall()
        for endpoint in endpoints:
            cur.execute(
                "INSERT INTO webhook_deliveries (endpoint_id, request_id, payload) VALUES (%s,%s,%s)",
                (endpoint["id"], request_id, Jsonb(payload)),
            )
    return len(endpoints)


def _send_one(url: str, secret: str, body: bytes) -> tuple[bool, int | None, str | None]:
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": "PortailClientESN/1.0 (+webhook)",
            "X-ESN-Signature": f"sha256={signature}",
            "X-ESN-Event": "request",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as response:
            response.read()
            return True, response.status, None
    except urllib.error.HTTPError as exc:
        return False, exc.code, f"HTTP {exc.code}"
    except Exception as exc:  # réseau, DNS, timeout...
        return False, None, str(exc)[:500]


def process_pending(limit: int = 20) -> int:
    """Traite les livraisons en attente (retry avec backoff exponentiel)."""
    processed = 0
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT d.id, d.attempts, d.payload, e.url, e.secret
                  FROM webhook_deliveries d
                  JOIN webhook_endpoints e ON e.id = d.endpoint_id
                 WHERE d.status IN ('pending','failed')
                   AND d.next_attempt <= now()
                   AND d.attempts < %s
                 ORDER BY d.id
                 LIMIT %s
                 FOR UPDATE SKIP LOCKED
                """,
                (config.WEBHOOK_MAX_ATTEMPTS, limit),
            )
            rows = cur.fetchall()
            for row in rows:
                cur.execute("UPDATE webhook_deliveries SET status = 'sending' WHERE id = %s", (row["id"],))

        for row in rows:
            body = json.dumps(row["payload"], ensure_ascii=False).encode("utf-8")
            ok, code, error = _send_one(row["url"], row["secret"], body)
            attempts = row["attempts"] + 1
            with conn.cursor() as cur:
                if ok:
                    cur.execute(
                        """
                        UPDATE webhook_deliveries
                           SET status='sent', attempts=%s, response_code=%s, sent_at=now(), last_error=NULL
                         WHERE id=%s
                        """,
                        (attempts, code, row["id"]),
                    )
                else:
                    # backoff : 30s, 2min, 8min, 30min...
                    delay_seconds = min(1800, 30 * (4 ** (attempts - 1)))
                    cur.execute(
                        """
                        UPDATE webhook_deliveries
                           SET status='failed', attempts=%s, response_code=%s, last_error=%s,
                               next_attempt = now() + (%s || ' seconds')::interval
                         WHERE id=%s
                        """,
                        (attempts, code, error, delay_seconds, row["id"]),
                    )
            processed += 1
    if processed:
        log.info("Webhooks traités : %s", processed)
    return processed
