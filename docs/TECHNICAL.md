# Documentation technique — Portail Client DigitGreen

## Sommaire

- [Architecture globale](#architecture-globale)
- [Base de données](#base-de-données)
- [API](#api)
- [Authentification et RBAC](#authentification-et-rbac)
- [Webhooks sortants](#webhooks-sortants)
- [Branding administratif](#branding-administratif)
- [Déploiement et exécution](#déploiement-et-exécution)

## Architecture globale

Le portail est une application **FastAPI** (Python 3.12) avec :

- une base **PostgreSQL 16** embarquée (via `pgserver`) localisée dans `pgdata/`;
- une **API REST** versionnée sous `/api/v1/`;
- une **SPA** Vanilla JS / CSS servie par FastAPI depuis `static/`;
- un **worker** asyncio pour les livraisons webhook.

Le frontend est découplé en modules ES natifs (`core.js`, `app.js`, `views-*.js`) et est servi tel quel depuis `static/`.

## Base de données

Schéma dans `db/schema.sql` : clients, utilisateurs, affectations, licences, contrats, demandes, FAQ, tokens API, audit, webhooks.

Table ajoutée pour le branding :

```sql
CREATE TABLE IF NOT EXISTS portal_settings (
  key         text PRIMARY KEY,
  value       text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);
```

## API

Principaux préfixes :

- `/api/v1/auth`
- `/api/v1/dashboard`
- `/api/v1/clients`
- `/api/v1/assets`
- `/api/v1/users`
- `/api/v1/contracts`
- `/api/v1/requests`
- `/api/v1/faq`
- `/api/v1/admin`
- `/api/v1/ingestion`

Documentation interactive : `http://127.0.0.1:8000/api/docs`.

## Authentification et RBAC

- JWT HS256 (Bearer) pour l’interface.
- Clés Bearer `esn_…` pour l’ingestion.
- Profils : Admin ESN, Gestionnaire, Gestionnaire lecture seule, User.
- Portée cloisonnée par `client_id`.

## Webhooks sortants

- Endpoint : `POST /api/v1/dev/webhook-sink`.
- Signature HMAC-SHA256 via en-têtes `X-ESN-Signature` / `X-ESN-Event`.
- Worker avec retries.

## Branding administratif

Le nom du portail et le logo se personnalisent depuis **Admin > Branding**. Les valeurs sont stockées dans la table `portal_settings` (`brand_name`, `logo_path`).

Endpoints :

- `GET /api/v1/portal-settings` — lecture publique (écran de connexion) ;
- `GET /api/v1/admin/portal-settings` — lecture pour le panneau d'administration ;
- `PUT /api/v1/admin/portal-settings` — mise à jour, réservée au profil **Admin ESN** (RBAC admin, 403 sinon).

Corps PUT typique :

```json
{ "brand_name": "Portail Client ESN", "logo_path": "/static/mon-logo.webp" }
```

Le module `static/js/branding.js` applique le branding au démarrage (`app.js`) et après enregistrement : titres de la sidebar et de l'écran de connexion, badge/logo et favicon. Les fichiers statiques sont servis avec `Cache-Control: no-cache` afin que les mises à jour soient prises en compte après rechargement.

## Déploiement et exécution

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py initdb --reset
.venv/bin/python manage.py run --port 8000
```

- Portail : `http://127.0.0.1:8000/`
- API docs : `http://127.0.0.1:8000/api/docs`
