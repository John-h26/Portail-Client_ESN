"""Sécurité : mots de passe, JWT, TOTP/MFA, RBAC et journal d'audit."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
import uuid
from typing import Any, Iterable

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.types.json import Jsonb

from . import config
from .db import get_db

bearer_scheme = HTTPBearer(auto_error=False)

# ---------------------------------------------------------------------------
# Mots de passe — scrypt (stdlib, aucun binaire natif requis)
# ---------------------------------------------------------------------------
_SCRYPT_N = 2 ** 14
_SCRYPT_R = 8
_SCRYPT_P = 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32
    )
    return "scrypt${}${}${}${}${}".format(
        _SCRYPT_N,
        _SCRYPT_R,
        _SCRYPT_P,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, n, r, p, salt_b64, hash_b64 = encoded.split("$")
        if algorithm != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=base64.b64decode(salt_b64),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(base64.b64decode(hash_b64)),
        )
        return hmac.compare_digest(digest, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


def validate_password_strength(password: str) -> None:
    """Politique de mot de passe fort (cahier des charges §2.2)."""
    errors = []
    if len(password) < 10:
        errors.append("10 caractères minimum")
    if not any(c.isupper() for c in password):
        errors.append("une majuscule")
    if not any(c.islower() for c in password):
        errors.append("une minuscule")
    if not any(c.isdigit() for c in password):
        errors.append("un chiffre")
    if not any(not c.isalnum() for c in password):
        errors.append("un caractère spécial")
    if errors:
        raise HTTPException(
            status_code=422,
            detail="Mot de passe trop faible : il doit contenir " + ", ".join(errors) + ".",
        )


# ---------------------------------------------------------------------------
# JWT
# ---------------------------------------------------------------------------
def create_access_token(user: dict) -> str:
    now = int(time.time())
    payload = {
        "sub": str(user["id"]),
        "email": user["email"],
        "role": user["role"],
        "iat": now,
        "exp": now + config.JWT_TTL_HOURS * 3600,
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, config.JWT_SECRET, algorithm=config.JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, config.JWT_SECRET, algorithms=[config.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Session expirée, veuillez vous reconnecter.") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Jeton d'authentification invalide.") from exc


# ---------------------------------------------------------------------------
# TOTP / MFA (RFC 6238, sans dépendance externe)
# ---------------------------------------------------------------------------
def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def totp_code(secret: str, at_time: float | None = None, step: int = 30, digits: int = 6) -> str:
    padded = secret + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded.upper())
    counter = int((at_time if at_time is not None else time.time()) // step)
    message = struct.pack(">Q", counter)
    digest = hmac.new(key, message, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(value).zfill(digits)


def verify_totp(secret: str, code: str, window: int = 1) -> bool:
    code = (code or "").strip().replace(" ", "")
    if len(code) != 6 or not code.isdigit():
        return False
    now = time.time()
    for offset in range(-window, window + 1):
        if hmac.compare_digest(totp_code(secret, now + offset * 30), code):
            return True
    return False


def otpauth_uri(secret: str, email: str) -> str:
    import urllib.parse

    issuer = urllib.parse.quote("Portail Client ESN")
    account = urllib.parse.quote(email)
    return f"otpauth://totp/{issuer}:{account}?secret={secret}&issuer={issuer}&algorithm=SHA1&digits=6&period=30"


# ---------------------------------------------------------------------------
# RBAC — matrice de permissions
# ---------------------------------------------------------------------------
PERMISSIONS: dict[str, set[str]] = {
    "admin": {"*"},
    "manager": {
        "dashboard.read",
        "clients.read",
        "assets.read", "assets.write",
        "users.read", "users.create", "users.update",
        "contracts.read",
        "requests.read", "requests.create", "requests.update",
        "exports.read",
        "faq.read",
    },
    "viewer": {
        "dashboard.read",
        "clients.read",
        "assets.read",
        "users.read",
        "contracts.read",
        "requests.read",
        "exports.read",
        "faq.read",
    },
    "user": {
        "dashboard.read",
        "clients.read",
        "assets.read_own",
        "users.read_self",
        "requests.read_own",
        "requests.create_specific",
        "faq.read",
    },
}


def has_perm(user: dict, perm: str) -> bool:
    perms = PERMISSIONS.get(user["role"], set())
    return "*" in perms or perm in perms


def require_perm(user: dict, perm: str) -> None:
    if not has_perm(user, perm):
        raise HTTPException(status_code=403, detail="Action non autorisée pour votre profil.")


def require_admin(user: dict) -> None:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Action réservée au profil Admin ESN.")


def require_staff(user: dict) -> None:
    """Admin ou Gestionnaire (exclut lecture seule et User)."""
    if user["role"] not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Action réservée aux profils de gestion.")


# ---------------------------------------------------------------------------
# Utilisateur courant & périmètre multi-tenant
# ---------------------------------------------------------------------------
USER_SELECT = """
SELECT u.*,
       c.code AS primary_client_code,
       c.name AS primary_client_name,
       COALESCE(
         (SELECT array_agg(DISTINCT x.client_id::text)
          FROM (
            SELECT uc.client_id FROM user_clients uc WHERE uc.user_id = u.id
            UNION
            SELECT u.primary_client_id WHERE u.primary_client_id IS NOT NULL
          ) x),
         '{}'
       ) AS client_ids
FROM users u
LEFT JOIN clients c ON c.id = u.primary_client_id
WHERE u.id = %(user_id)s
"""


def load_user(conn, user_id: str | uuid.UUID) -> dict | None:
    with conn.cursor() as cur:
        cur.execute(USER_SELECT, {"user_id": str(user_id)})
        return cur.fetchone()


def serialize_user(user: dict) -> dict:
    return {
        "id": str(user["id"]),
        "email": user["email"],
        "full_name": user["full_name"],
        "role": user["role"],
        "role_label": config.ROLE_LABELS.get(user["role"], user["role"]),
        "status": user["status"],
        "primary_client_id": str(user["primary_client_id"]) if user.get("primary_client_id") else None,
        "primary_client_code": user.get("primary_client_code"),
        "primary_client_name": user.get("primary_client_name"),
        "job_title": user.get("job_title"),
        "department": user.get("department"),
        "manager_name": user.get("manager_name"),
        "phone": user.get("phone"),
        "matricule": user.get("matricule"),
        "mfa_enabled": user.get("mfa_enabled", False),
        "last_login_at": user.get("last_login_at"),
        "client_ids": [str(x) for x in (user.get("client_ids") or [])],
    }


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    conn=Depends(get_db),
) -> dict:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=401, detail="Authentification requise.")
    payload = decode_token(credentials.credentials)
    user = load_user(conn, payload.get("sub", ""))
    if not user:
        raise HTTPException(status_code=401, detail="Compte introuvable.")
    if user["status"] != "active":
        raise HTTPException(status_code=403, detail="Compte suspendu ou archivé.")
    # Exigence MFA pour les profils sensibles (activable en production)
    if config.ENFORCE_MFA and user["role"] in ("admin", "manager") and not user["mfa_enabled"]:
        raise HTTPException(
            status_code=403,
            detail="Authentification multifacteur obligatoire : activez la MFA dans votre profil.",
        )
    user["_conn"] = conn
    return user


def allowed_client_ids(conn, user: dict) -> list[str]:
    """Liste des clients accessibles au profil (sans doublon)."""
    if user["role"] == "admin":
        with conn.cursor() as cur:
            cur.execute("SELECT id::text FROM clients WHERE is_active ORDER BY name")
            return [row["id"] for row in cur.fetchall()]
    ids = {str(x) for x in (user.get("client_ids") or [])}
    if user.get("primary_client_id"):
        ids.add(str(user["primary_client_id"]))
    return sorted(ids)


def resolve_scope(conn, user: dict, requested_client: str | None) -> list[str]:
    allowed = allowed_client_ids(conn, user)
    if requested_client and requested_client.upper() not in ("ALL", ""):
        try:
            uuid.UUID(str(requested_client))
        except (ValueError, AttributeError):
            # Accepte aussi un code client (ACME) pour confort d'usage
            with conn.cursor() as cur:
                cur.execute("SELECT id::text FROM clients WHERE code = %s", (requested_client.upper(),))
                row = cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Client inconnu.")
                requested_client = row["id"]
        if str(requested_client) not in allowed:
            raise HTTPException(status_code=403, detail="Ce client n'est pas dans votre périmètre.")
        return [str(requested_client)]
    return allowed


def ensure_client_access(conn, user: dict, client_id: str | uuid.UUID) -> None:
    if str(client_id) not in allowed_client_ids(conn, user):
        raise HTTPException(status_code=403, detail="Accès inter-client refusé (cloisonnement).")


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------
def client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def audit(
    conn,
    *,
    action: str,
    user: dict | None = None,
    actor_type: str = "user",
    actor_id: str | None = None,
    actor_email: str | None = None,
    client_id: str | uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    details: dict | None = None,
    request: Request | None = None,
) -> None:
    if user:
        actor_type = "user"
        actor_id = str(user["id"])
        actor_email = user["email"]
        if client_id is None and user.get("primary_client_id"):
            client_id = user.get("primary_client_id")
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO audit_log
              (actor_type, actor_id, actor_email, client_id, action,
               resource_type, resource_id, details, ip, user_agent)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                actor_type,
                actor_id,
                actor_email,
                str(client_id) if client_id else None,
                action,
                resource_type,
                str(resource_id) if resource_id else None,
                Jsonb(details or {}),
                client_ip(request),
                request.headers.get("user-agent") if request else None,
            ),
        )


def paginate(items: list, page: int, page_size: int) -> dict:
    total = len(items)
    start = max(0, (page - 1) * page_size)
    return {
        "items": items[start:start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
    }
