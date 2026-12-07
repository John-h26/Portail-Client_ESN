"""Configuration centrale du Portail Client ESN."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env.local"


def _load_env_file() -> None:
    """Charge .env.local (généré par manage.py initdb) sans écraser l'environnement."""
    if not ENV_FILE.exists():
        return
    for raw_line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file()

DATABASE_URL = os.environ.get("DATABASE_URL", "")
JWT_SECRET = os.environ.get("JWT_SECRET", "")
JWT_ALGORITHM = "HS256"
JWT_TTL_HOURS = int(os.environ.get("JWT_TTL_HOURS", "8"))

APP_NAME = "Portail Client ESN"
APP_VERSION = "1.0.0"

UPLOAD_DIR = BASE_DIR / "storage" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))

# En production : ENFORCE_MFA=true pour rendre la MFA obligatoire aux profils
# Admin et Gestionnaire (exigence du cahier des charges §2.2). Désactivé par
# défaut sur la maquette de démonstration pour ne pas bloquer la recette.
ENFORCE_MFA = os.environ.get("ENFORCE_MFA", "false").lower() in ("1", "true", "yes")

WEBHOOK_POLL_SECONDS = float(os.environ.get("WEBHOOK_POLL_SECONDS", "5"))
WEBHOOK_MAX_ATTEMPTS = int(os.environ.get("WEBHOOK_MAX_ATTEMPTS", "5"))

ROLE_LABELS = {
    "admin": "Admin ESN",
    "manager": "Gestionnaire",
    "viewer": "Gestionnaire lecture seule",
    "user": "User",
}

ASSET_TYPE_LABELS = {
    "laptop": "PC Portable",
    "desktop": "PC Fixe",
    "mac": "Mac",
    "mobile": "Mobile",
    "other": "Autre",
}

ASSET_STATUS_LABELS = {
    "in_service": "En service",
    "in_stock": "En stock",
    "in_repair": "En réparation",
    "returned": "Restitué",
}

REQUEST_TYPE_LABELS = {
    "onboarding": "Onboarding",
    "specific": "Demande spécifique",
    "offboarding": "Offboarding",
}

REQUEST_STATUS_LABELS = {
    "submitted": "Soumise",
    "in_progress": "En cours de traitement",
    "waiting_client": "En attente client",
    "closed": "Clôturée",
    "cancelled": "Annulée",
}

CONTRACT_TYPE_LABELS = {
    "hours_pack": "Carnet d'heures",
    "unlimited": "Forfait illimité",
    "tickets_pack": "Pack tickets",
    "regie": "Régie",
}
