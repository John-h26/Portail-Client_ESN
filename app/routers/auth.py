"""Authentification, profil, MFA."""
from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import config
from ..db import get_db
from ..schemas import LoginIn, MfaDisableIn, MfaEnableIn, PasswordChangeIn
from ..security import (
    allowed_client_ids,
    audit,
    create_access_token,
    generate_totp_secret,
    get_current_user,
    hash_password,
    load_user,
    otpauth_uri,
    serialize_user,
    validate_password_strength,
    verify_password,
    verify_totp,
)

router = APIRouter(prefix="/auth", tags=["Authentification"])

# Limitation simple des tentatives (mémoire process)
_attempts: dict[str, list[float]] = {}
_WINDOW = 300
_MAX_ATTEMPTS = 10


def _rate_limit(key: str) -> None:
    now = time.time()
    history = [t for t in _attempts.get(key, []) if now - t < _WINDOW]
    if len(history) >= _MAX_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Trop de tentatives de connexion. Réessayez dans quelques minutes.")
    history.append(now)
    _attempts[key] = history


def _clients_payload(conn, user: dict) -> list[dict]:
    ids = allowed_client_ids(conn, user)
    if not ids:
        return []
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id::text, code, name, is_esn FROM clients WHERE id = ANY(%s::uuid[]) ORDER BY name",
            (ids,),
        )
        return cur.fetchall()


@router.post("/login", summary="Connexion e-mail / mot de passe (+ MFA)")
def login(payload: LoginIn, request: Request, conn=Depends(get_db)):
    email = payload.email.lower().strip()
    _rate_limit(f"{email}|{request.client.host if request.client else '?'}")

    with conn.cursor() as cur:
        cur.execute("SELECT id FROM users WHERE email = %s", (email,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Identifiants incorrects.")
    user = load_user(conn, row["id"])
    if not user or user["status"] not in ("active", "pending"):
        raise HTTPException(status_code=403, detail="Compte désactivé. Contactez votre administrateur.")

    if user.get("locked_until") and user["locked_until"] > datetime.now(timezone.utc):
        raise HTTPException(status_code=423, detail="Compte temporairement verrouillé après plusieurs échecs.")

    if not verify_password(payload.password, user["password_hash"]):
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE users
                   SET failed_logins = failed_logins + 1,
                       locked_until = CASE WHEN failed_logins + 1 >= 5 THEN now() + interval '15 minutes' ELSE locked_until END
                 WHERE id = %s
                """,
                (user["id"],),
            )
        audit(conn, action="auth.login_failed", user=None, actor_email=email, request=request,
              resource_type="user", resource_id=str(user["id"]))
        raise HTTPException(status_code=401, detail="Identifiants incorrects.")

    if user["mfa_enabled"]:
        if not payload.mfa_code:
            raise HTTPException(
                status_code=401,
                detail={"code": "mfa_required", "message": "Code d'authentification à deux facteurs requis."},
            )
        if not verify_totp(user["mfa_secret"], payload.mfa_code):
            raise HTTPException(status_code=401, detail="Code MFA invalide ou expiré.")

    with conn.cursor() as cur:
        cur.execute(
            "UPDATE users SET last_login_at = now(), failed_logins = 0, locked_until = NULL WHERE id = %s",
            (user["id"],),
        )
    audit(conn, action="auth.login", user=user, request=request)

    token = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": config.JWT_TTL_HOURS * 3600,
        "user": serialize_user(user),
        "clients": _clients_payload(conn, user),
        "mfa_required": False,
    }


@router.get("/me", summary="Profil et périmètre de l'utilisateur connecté")
def me(user=Depends(get_current_user), conn=Depends(get_db)):
    return {
        "user": serialize_user(user),
        "clients": _clients_payload(conn, user),
        "mfa_policy": {
            "enforced": config.ENFORCE_MFA,
            "required_for_role": user["role"] in ("admin", "manager"),
        },
    }


@router.post("/logout", summary="Déconnexion (journalisée)")
def logout(request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    audit(conn, action="auth.logout", user=user, request=request)
    return {"ok": True}


@router.post("/password", summary="Changement de mot de passe")
def change_password(payload: PasswordChangeIn, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    if not verify_password(payload.current_password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Mot de passe actuel incorrect.")
    validate_password_strength(payload.new_password)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE users SET password_hash = %s WHERE id = %s",
            (hash_password(payload.new_password), user["id"]),
        )
    audit(conn, action="auth.password_changed", user=user, request=request)
    return {"ok": True}


@router.post("/mfa/setup", summary="Générer un secret TOTP (non activé)")
def mfa_setup(user=Depends(get_current_user)):
    secret = generate_totp_secret()
    return {"secret": secret, "otpauth_uri": otpauth_uri(secret, user["email"])}


@router.post("/mfa/enable", summary="Activer la MFA après vérification du code")
def mfa_enable(payload: MfaEnableIn, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    if not verify_totp(payload.secret, payload.code):
        raise HTTPException(status_code=400, detail="Code TOTP invalide.")
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE users SET mfa_enabled = true, mfa_secret = %s WHERE id = %s",
            (payload.secret, user["id"]),
        )
    audit(conn, action="auth.mfa_enabled", user=user, request=request)
    return {"ok": True}


@router.post("/mfa/disable", summary="Désactiver la MFA")
def mfa_disable(payload: MfaDisableIn, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    if not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Mot de passe incorrect.")
    if config.ENFORCE_MFA and user["role"] in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="La MFA est obligatoire pour votre profil.")
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE users SET mfa_enabled = false, mfa_secret = NULL WHERE id = %s",
            (user["id"],),
        )
    audit(conn, action="auth.mfa_disabled", user=user, request=request)
    return {"ok": True}
