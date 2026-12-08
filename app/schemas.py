"""Schémas Pydantic (validation entrées / documentation OpenAPI)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

Role = Literal["admin", "manager", "viewer", "user"]
UserStatus = Literal["active", "suspended", "pending", "archived"]
AssetType = Literal["laptop", "desktop", "mac", "mobile", "other"]
AssetStatus = Literal["in_service", "in_stock", "in_repair", "returned"]
RequestType = Literal["onboarding", "specific", "offboarding"]
RequestStatus = Literal["submitted", "in_progress", "waiting_client", "closed", "cancelled"]


class Base(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


# ----------------------------- Authentification -----------------------------
class LoginIn(Base):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    mfa_code: str | None = None


class PasswordChangeIn(Base):
    current_password: str
    new_password: str


class MfaEnableIn(Base):
    code: str
    secret: str


class MfaDisableIn(Base):
    password: str


# --------------------------------- Utilisateurs ------------------------------
class UserCreateIn(Base):
    full_name: str = Field(min_length=2, max_length=160)
    email: EmailStr
    role: Role = "user"
    status: UserStatus = "active"
    primary_client_id: str | None = None
    client_ids: list[str] = []
    job_title: str | None = None
    department: str | None = None
    manager_name: str | None = None
    phone: str | None = None
    matricule: str | None = None
    password: str | None = None


class UserUpdateIn(Base):
    full_name: str | None = None
    email: EmailStr | None = None
    role: Role | None = None
    status: UserStatus | None = None
    primary_client_id: str | None = None
    client_ids: list[str] | None = None
    job_title: str | None = None
    department: str | None = None
    manager_name: str | None = None
    phone: str | None = None
    matricule: str | None = None


# ----------------------------------- Parc -----------------------------------
class AssetCreateIn(Base):
    client_id: str
    serial_number: str = Field(min_length=2, max_length=120)
    hostname: str | None = None
    type: AssetType = "laptop"
    brand: str | None = None
    model: str | None = None
    os: str | None = None
    purchase_date: date | None = None
    warranty_end: date | None = None
    status: AssetStatus = "in_stock"
    assigned_user_id: str | None = None
    last_checkin_at: datetime | None = None


class AssetUpdateIn(Base):
    hostname: str | None = None
    serial_number: str | None = None
    type: AssetType | None = None
    brand: str | None = None
    model: str | None = None
    os: str | None = None
    purchase_date: date | None = None
    warranty_end: date | None = None
    status: AssetStatus | None = None
    assigned_user_id: str | None = None
    last_checkin_at: datetime | None = None


class AssetAssignIn(Base):
    user_id: str | None = None
    note: str | None = None


# -------------------------------- Contrats ----------------------------------
class SubscriptionCreateIn(Base):
    client_id: str
    vendor: str
    label: str
    quantity_subscribed: int = Field(default=0, ge=0)
    quantity_assigned: int = Field(default=0, ge=0)
    renewal_date: date | None = None
    status: Literal["active", "expiring", "ended"] = "active"


class SubscriptionUpdateIn(Base):
    vendor: str | None = None
    label: str | None = None
    quantity_subscribed: int | None = Field(default=None, ge=0)
    quantity_assigned: int | None = Field(default=None, ge=0)
    renewal_date: date | None = None
    status: Literal["active", "expiring", "ended"] | None = None


class ContractCreateIn(Base):
    client_id: str
    ref: str
    label: str
    contract_type: Literal["hours_pack", "unlimited", "tickets_pack", "regie"] = "hours_pack"
    starts_on: date | None = None
    ends_on: date | None = None
    notice_days: int = Field(default=30, ge=0)
    included_quantity: float = Field(default=0, ge=0)
    consumed_quantity: float = Field(default=0, ge=0)
    unit: Literal["h", "tickets"] = "h"
    status: Literal["active", "expiring", "ended"] = "active"


class ContractUpdateIn(Base):
    label: str | None = None
    contract_type: Literal["hours_pack", "unlimited", "tickets_pack", "regie"] | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    notice_days: int | None = Field(default=None, ge=0)
    included_quantity: float | None = Field(default=None, ge=0)
    consumed_quantity: float | None = Field(default=None, ge=0)
    unit: Literal["h", "tickets"] | None = None
    status: Literal["active", "expiring", "ended"] | None = None


class ServiceCreateIn(Base):
    client_id: str
    name: str
    scope: str | None = None
    sla: str | None = None
    status: Literal["active", "suspended", "ended"] = "active"


class ServiceUpdateIn(Base):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    scope: str | None = None
    sla: str | None = None
    status: Literal["active", "suspended", "ended"] | None = None


# ---------------------------------- Demandes ---------------------------------
class RequestCreateIn(Base):
    type: RequestType
    client_id: str | None = None
    priority: Literal["low", "normal", "high"] = "normal"
    subject: str | None = None
    description: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    target_user_id: str | None = None
    target_asset_id: str | None = None


class RequestStatusIn(Base):
    status: RequestStatus
    comment: str | None = None


class RequestAdminUpdateIn(Base):
    subject: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    priority: Literal["low", "normal", "high"] | None = None


class RequestCommentIn(Base):
    comment: str = Field(min_length=1, max_length=4000)


# ------------------------------------ FAQ ------------------------------------
class FaqCreateIn(Base):
    category: str
    question: str
    answer: str
    position: int = 0
    is_active: bool = True


class FaqUpdateIn(Base):
    category: str | None = None
    question: str | None = None
    answer: str | None = None
    position: int | None = None
    is_active: bool | None = None


# ------------------------------ Administration -------------------------------
class ClientCreateIn(Base):
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Z0-9_-]+$")
    name: str


class ApiTokenCreateIn(Base):
    label: str
    client_id: str | None = None
    scopes: list[Literal["read", "write"]] = ["read", "write"]
    expires_at: datetime | None = None
    ip_allowlist: list[str] | None = None


class WebhookEndpointCreateIn(Base):
    label: str
    url: str
    secret: str = Field(min_length=8)
    client_id: str | None = None

class PortalSettingsUpdateIn(Base):
    brand_name: str = Field(min_length=1, max_length=120)
    logo_path: str = Field(min_length=0, max_length=255)


class RestoreBackupIn(Base):
    name: str = Field(min_length=1, max_length=180, pattern=r"^[A-Za-z0-9._-]+\.json$")


class DemoModeIn(Base):
    enabled: bool


# ------------------------------ API d'ingestion ------------------------------
class UserIngest(Base):
    email: EmailStr
    full_name: str
    role: Literal["manager", "viewer", "user"] = "user"
    status: UserStatus = "active"
    job_title: str | None = None
    department: str | None = None
    manager_name: str | None = None
    phone: str | None = None
    matricule: str | None = None
    password: str | None = None


class AssetIngest(Base):
    serial_number: str
    hostname: str | None = None
    type: AssetType = "laptop"
    brand: str | None = None
    model: str | None = None
    os: str | None = None
    purchase_date: date | None = None
    warranty_end: date | None = None
    status: AssetStatus = "in_stock"
    assigned_user_email: EmailStr | None = None
    last_checkin_at: datetime | None = None


class SubscriptionIngest(Base):
    vendor: str
    label: str
    quantity_subscribed: int = Field(default=0, ge=0)
    quantity_assigned: int = Field(default=0, ge=0)
    renewal_date: date | None = None
    status: Literal["active", "expiring", "ended"] = "active"


class ContractIngest(Base):
    ref: str
    label: str
    contract_type: Literal["hours_pack", "unlimited", "tickets_pack", "regie"] = "hours_pack"
    starts_on: date | None = None
    ends_on: date | None = None
    notice_days: int = Field(default=30, ge=0)
    included_quantity: float = Field(default=0, ge=0)
    consumed_quantity: float = Field(default=0, ge=0)
    unit: Literal["h", "tickets"] = "h"
    status: Literal["active", "expiring", "ended"] = "active"


class RequestPatchIn(Base):
    status: RequestStatus | None = None
    comment: str | None = None
    psa_ticket_ref: str | None = None
    assigned_to_email: EmailStr | None = None
