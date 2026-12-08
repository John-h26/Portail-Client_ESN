-- ============================================================================
--  PORTAIL CLIENT ESN — SCHÉMA POSTGRESQL (V1)
--  Multi-tenant strict, RBAC, parc, contrats, demandes, API & audit.
--  PostgreSQL >= 14 (testé sur PostgreSQL 16)
-- ============================================================================

BEGIN;

-- ---------------------------------------------------------------------------
-- 0. FONCTIONS UTILITAIRES
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN
  NEW.updated_at = now();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ---------------------------------------------------------------------------
-- 1. CLIENTS (TENANTS)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS clients (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code         text NOT NULL UNIQUE,             -- ex. ACME, NOVA, KINETIC
  name         text NOT NULL,
  is_esn       boolean NOT NULL DEFAULT false,   -- tenant interne ESN
  is_active    boolean NOT NULL DEFAULT true,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- 2. UTILISATEURS & RÔLES (RBAC)
--    admin    : Admin ESN (tous les clients)
--    manager  : Gestionnaire (périmètre client, CRUD hors Admin)
--    viewer   : Gestionnaire lecture seule
--    user     : Collaborateur (son profil / son matériel)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email              text NOT NULL,
  full_name          text NOT NULL,
  password_hash      text NOT NULL,
  role               text NOT NULL CHECK (role IN ('admin','manager','viewer','user')),
  status             text NOT NULL DEFAULT 'active'
                     CHECK (status IN ('active','suspended','pending','archived')),
  primary_client_id  uuid REFERENCES clients(id) ON DELETE SET NULL,
  job_title          text,
  department         text,
  manager_name       text,
  phone              text,
  matricule          text,
  mfa_enabled        boolean NOT NULL DEFAULT false,
  mfa_secret         text,
  last_login_at      timestamptz,
  failed_logins      integer NOT NULL DEFAULT 0,
  locked_until       timestamptz,
  created_at         timestamptz NOT NULL DEFAULT now(),
  updated_at         timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT users_email_lower_chk CHECK (email = lower(email)),
  CONSTRAINT users_email_format_chk CHECK (position('@' IN email) > 1),
  CONSTRAINT users_scope_chk CHECK (role = 'admin' OR primary_client_id IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS users_email_uidx ON users (email);
CREATE INDEX IF NOT EXISTS users_client_idx ON users (primary_client_id);
CREATE INDEX IF NOT EXISTS users_role_idx ON users (role);

-- Rattachement multi-clients (groupes multi-filiales)
CREATE TABLE IF NOT EXISTS user_clients (
  user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  client_id  uuid NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, client_id)
);

-- ---------------------------------------------------------------------------
-- 3. PARC INFORMATIQUE
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS assets (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id         uuid NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
  serial_number     text NOT NULL,
  hostname          text,
  type              text NOT NULL DEFAULT 'laptop'
                    CHECK (type IN ('laptop','desktop','mac','mobile','other')),
  brand             text,
  model             text,
  os                text,
  purchase_date     date,
  warranty_end      date,
  status            text NOT NULL DEFAULT 'in_stock'
                    CHECK (status IN ('in_service','in_stock','in_repair','returned')),
  assigned_user_id  uuid REFERENCES users(id) ON DELETE SET NULL,
  last_checkin_at   timestamptz,
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT assets_serial_unique UNIQUE (client_id, serial_number)
);
CREATE INDEX IF NOT EXISTS assets_client_idx ON assets (client_id);
CREATE INDEX IF NOT EXISTS assets_user_idx ON assets (assigned_user_id);
CREATE INDEX IF NOT EXISTS assets_status_idx ON assets (status);
CREATE INDEX IF NOT EXISTS assets_warranty_idx ON assets (warranty_end);

-- Historique des mouvements matériels
CREATE TABLE IF NOT EXISTS asset_movements (
  id          bigserial PRIMARY KEY,
  asset_id    uuid NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  user_id     uuid REFERENCES users(id) ON DELETE SET NULL,
  action      text NOT NULL,          -- assigned / unassigned / status_changed / checkin ...
  note        text,
  actor_email text,
  occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS asset_movements_asset_idx ON asset_movements (asset_id, occurred_at DESC);

-- ---------------------------------------------------------------------------
-- 4. ABONNEMENTS, SERVICES MANAGÉS & CONTRATS DE SUPPORT
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS subscriptions (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id           uuid NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
  vendor              text NOT NULL,
  label               text NOT NULL,
  quantity_subscribed integer NOT NULL DEFAULT 0 CHECK (quantity_subscribed >= 0),
  quantity_assigned   integer NOT NULL DEFAULT 0 CHECK (quantity_assigned >= 0),
  renewal_date        date,
  status              text NOT NULL DEFAULT 'active'
                      CHECK (status IN ('active','expiring','ended')),
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT subscriptions_unique UNIQUE (client_id, vendor, label)
);
CREATE INDEX IF NOT EXISTS subscriptions_client_idx ON subscriptions (client_id);

-- Licences nominatives (attribution utilisateur <-> abonnement)
CREATE TABLE IF NOT EXISTS user_licenses (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  subscription_id uuid NOT NULL REFERENCES subscriptions(id) ON DELETE CASCADE,
  assigned_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, subscription_id)
);

CREATE TABLE IF NOT EXISTS managed_services (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id  uuid NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
  name       text NOT NULL,
  scope      text,
  sla        text,
  status     text NOT NULL DEFAULT 'active'
             CHECK (status IN ('active','suspended','ended')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (client_id, name)
);
CREATE INDEX IF NOT EXISTS managed_services_client_idx ON managed_services (client_id);

CREATE TABLE IF NOT EXISTS support_contracts (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id         uuid NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
  ref               text NOT NULL,
  label             text NOT NULL,
  contract_type     text NOT NULL DEFAULT 'hours_pack'
                    CHECK (contract_type IN ('hours_pack','unlimited','tickets_pack','regie')),
  starts_on         date,
  ends_on           date,
  notice_days       integer NOT NULL DEFAULT 30,
  included_quantity numeric(10,2) NOT NULL DEFAULT 0,
  consumed_quantity numeric(10,2) NOT NULL DEFAULT 0,
  unit              text NOT NULL DEFAULT 'h' CHECK (unit IN ('h','tickets')),
  status            text NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active','expiring','ended')),
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT support_contracts_ref_unique UNIQUE (client_id, ref)
);
CREATE INDEX IF NOT EXISTS support_contracts_client_idx ON support_contracts (client_id);

-- ---------------------------------------------------------------------------
-- 5. DEMANDES / WORKFLOWS (ONBOARDING, SPÉCIFIQUE, OFFBOARDING)
-- ---------------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS request_ref_seq START WITH 205;

CREATE TABLE IF NOT EXISTS requests (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  ref             text NOT NULL UNIQUE DEFAULT ('DEM-' || lpad(nextval('request_ref_seq')::text, 3, '0')),
  client_id       uuid NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
  type            text NOT NULL CHECK (type IN ('onboarding','specific','offboarding')),
  status          text NOT NULL DEFAULT 'submitted'
                  CHECK (status IN ('submitted','in_progress','waiting_client','closed','cancelled')),
  priority        text NOT NULL DEFAULT 'normal' CHECK (priority IN ('low','normal','high')),
  subject         text NOT NULL,
  description     text,
  payload         jsonb NOT NULL DEFAULT '{}'::jsonb,
  target_user_id  uuid REFERENCES users(id) ON DELETE SET NULL,
  target_asset_id uuid REFERENCES assets(id) ON DELETE SET NULL,
  created_by      uuid REFERENCES users(id) ON DELETE SET NULL,
  assigned_to     uuid REFERENCES users(id) ON DELETE SET NULL,
  psa_ticket_ref  text,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  closed_at       timestamptz
);
CREATE INDEX IF NOT EXISTS requests_client_idx ON requests (client_id, created_at DESC);
CREATE INDEX IF NOT EXISTS requests_status_idx ON requests (status);
CREATE INDEX IF NOT EXISTS requests_creator_idx ON requests (created_by);

CREATE TABLE IF NOT EXISTS request_events (
  id          bigserial PRIMARY KEY,
  request_id  uuid NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
  status_from text,
  status_to   text,
  comment     text,
  actor_id    uuid REFERENCES users(id) ON DELETE SET NULL,
  actor_email text,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS request_events_request_idx ON request_events (request_id, created_at);

CREATE TABLE IF NOT EXISTS request_attachments (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  request_id  uuid NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
  filename    text NOT NULL,
  stored_name text NOT NULL,
  mime_type   text,
  size_bytes  bigint NOT NULL DEFAULT 0,
  uploaded_by uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS request_attachments_request_idx ON request_attachments (request_id);

-- ---------------------------------------------------------------------------
-- 6. FAQ
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS faq_entries (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  category   text NOT NULL,
  question   text NOT NULL,
  answer     text NOT NULL,
  position   integer NOT NULL DEFAULT 0,
  is_active  boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- 6. PARAMÈTRES DU PORTAIL (BRANDING ADMIN)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS portal_settings (
  key         text PRIMARY KEY,
  value       text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- 7. CLÉS D'API, AUDIT, WEBHOOKS
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS api_tokens (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id    uuid REFERENCES clients(id) ON DELETE CASCADE, -- NULL = tous les clients (admin)
  label        text NOT NULL,
  token_prefix text NOT NULL UNIQUE,
  token_hash   text NOT NULL,
  scopes       text[] NOT NULL DEFAULT ARRAY['read','write'],
  ip_allowlist text[],
  created_by   uuid REFERENCES users(id) ON DELETE SET NULL,
  last_used_at timestamptz,
  expires_at   timestamptz,
  revoked_at   timestamptz,
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS api_tokens_client_idx ON api_tokens (client_id);

CREATE TABLE IF NOT EXISTS audit_log (
  id            bigserial PRIMARY KEY,
  occurred_at   timestamptz NOT NULL DEFAULT now(),
  actor_type    text NOT NULL DEFAULT 'user' CHECK (actor_type IN ('user','api','system')),
  actor_id      text,
  actor_email   text,
  client_id     uuid REFERENCES clients(id) ON DELETE SET NULL,
  action        text NOT NULL,
  resource_type text,
  resource_id   text,
  details       jsonb NOT NULL DEFAULT '{}'::jsonb,
  ip            text,
  user_agent    text
);
CREATE INDEX IF NOT EXISTS audit_log_time_idx ON audit_log (occurred_at DESC);
CREATE INDEX IF NOT EXISTS audit_log_client_idx ON audit_log (client_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS audit_log_action_idx ON audit_log (action);

CREATE TABLE IF NOT EXISTS webhook_endpoints (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id  uuid REFERENCES clients(id) ON DELETE CASCADE, -- NULL = tous les clients
  label      text NOT NULL,
  url        text NOT NULL,
  secret     text NOT NULL,
  is_active  boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
  id            bigserial PRIMARY KEY,
  endpoint_id   uuid NOT NULL REFERENCES webhook_endpoints(id) ON DELETE CASCADE,
  request_id    uuid NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
  payload       jsonb NOT NULL,
  status        text NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','sending','sent','failed')),
  attempts      integer NOT NULL DEFAULT 0,
  next_attempt  timestamptz NOT NULL DEFAULT now(),
  response_code integer,
  last_error    text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  sent_at       timestamptz
);
CREATE INDEX IF NOT EXISTS webhook_deliveries_pending_idx ON webhook_deliveries (status, next_attempt);
CREATE INDEX IF NOT EXISTS webhook_deliveries_request_idx ON webhook_deliveries (request_id);

-- Payloads reçus par le simulateur PSA local (preuve de fonctionnement)
CREATE TABLE IF NOT EXISTS webhook_received (
  id         bigserial PRIMARY KEY,
  received_at timestamptz NOT NULL DEFAULT now(),
  signature  text,
  payload    jsonb NOT NULL
);

-- ---------------------------------------------------------------------------
-- 8. TRIGGERS updated_at
-- ---------------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_clients_updated ON clients;
CREATE TRIGGER trg_clients_updated BEFORE UPDATE ON clients
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

DROP TRIGGER IF EXISTS trg_users_updated ON users;
CREATE TRIGGER trg_users_updated BEFORE UPDATE ON users
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

DROP TRIGGER IF EXISTS trg_assets_updated ON assets;
CREATE TRIGGER trg_assets_updated BEFORE UPDATE ON assets
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

DROP TRIGGER IF EXISTS trg_subscriptions_updated ON subscriptions;
CREATE TRIGGER trg_subscriptions_updated BEFORE UPDATE ON subscriptions
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

DROP TRIGGER IF EXISTS trg_contracts_updated ON support_contracts;
CREATE TRIGGER trg_contracts_updated BEFORE UPDATE ON support_contracts
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

DROP TRIGGER IF EXISTS trg_requests_updated ON requests;
CREATE TRIGGER trg_requests_updated BEFORE UPDATE ON requests
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ---------------------------------------------------------------------------
-- 9. VUES MÉTIER
-- ---------------------------------------------------------------------------

-- Vue synthétique du parc avec utilisateur affecté
CREATE OR REPLACE VIEW v_assets AS
SELECT a.*,
       c.code  AS client_code,
       c.name  AS client_name,
       u.full_name AS assigned_user_name,
       u.email     AS assigned_user_email
FROM assets a
JOIN clients c ON c.id = a.client_id
LEFT JOIN users u ON u.id = a.assigned_user_id;

-- Contrats avec solde restant
CREATE OR REPLACE VIEW v_contracts AS
SELECT sc.*,
       c.code AS client_code,
       c.name AS client_name,
       (sc.included_quantity - sc.consumed_quantity) AS remaining_quantity,
       ROUND(100.0 * sc.consumed_quantity / NULLIF(sc.included_quantity, 0), 1) AS consumption_pct
FROM support_contracts sc
JOIN clients c ON c.id = sc.client_id;

-- Demandes avec informations client & auteur
CREATE OR REPLACE VIEW v_requests AS
SELECT r.*,
       c.code AS client_code,
       c.name AS client_name,
       u.full_name AS created_by_name,
       u.email     AS created_by_email
FROM requests r
JOIN clients c ON c.id = r.client_id
LEFT JOIN users u ON u.id = r.created_by;

COMMIT;
