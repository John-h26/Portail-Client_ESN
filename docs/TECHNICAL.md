# Documentation technique — Portail Client DigitGreen

## Sommaire

- [Architecture globale](#architecture-globale)
- [Base de données](#base-de-données)
- [API](#api)
- [Authentification et RBAC](#authentification-et-rbac)
- [Mise à jour des utilisateurs via l'API](#mise-à-jour-des-utilisateurs-via-lapi)
- [Webhooks sortants](#webhooks-sortants)
- [Branding administratif](#branding-administratif)
- [Maintenance](#maintenance)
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

## Mise à jour des utilisateurs via l'API

L'API d'ingestion permet de créer ou de mettre à jour un utilisateur en une seule opération (upsert) :

```http
POST /api/v1/clients/{client_code}/users
Authorization: Bearer esn_...
Content-Type: application/json
```

L'alias `PUT` est accepté. La clé de réconciliation est l'adresse e-mail professionnelle, normalisée en minuscules. Le corps peut contenir un objet unique ou un tableau d'objets (traitement en lot).

### Champs du corps

| Champ | Obligatoire | Description |
| --- | --- | --- |
| `email` | oui | Clé de réconciliation (`EmailStr`). Un e-mail déjà rattaché à un autre tenant renvoie `409`. |
| `full_name` | oui | Nom complet. |
| `role` | non | `manager`, `viewer` ou `user` (pas d'admin via l'API). Défaut : `user`. |
| `status` | non | `active`, `suspended`, `pending` ou `archived`. Défaut : `active`. |
| `job_title` | non | Poste. |
| `department` | non | Service / département. |
| `manager_name` | non | Responsable hiérarchique. |
| `phone` | non | Téléphone. |
| `matricule` | non | Matricule interne. |
| `password` | non | S'il est fourni, remplace le mot de passe (politique de robustesse validée). Sans mot de passe lors d'une création, le compte est créé en statut `pending`. |

### Exemples

Création complète :

```bash
curl -X POST http://127.0.0.1:8000/api/v1/clients/ACME/users \
  -H "Authorization: Bearer esn_demo01_DemoTokenPortailESN2026" \
  -H "Content-Type: application/json" \
  -d '{
    "email": "j.dupont@acme-ind.fr",
    "full_name": "Julien Dupont",
    "role": "user",
    "status": "active",
    "job_title": "Technicien",
    "department": "Maintenance",
    "phone": "+33 1 23 45 67 89",
    "matricule": "ACME-1042",
    "password": "MotDePasse!2026"
  }'
```

Mise à jour partielle (le mot de passe est conservé s'il n'est pas fourni) :

```bash
curl -X POST http://127.0.0.1:8000/api/v1/clients/ACME/users \
  -H "Authorization: Bearer esn_demo01_DemoTokenPortailESN2026" \
  -H "Content-Type: application/json" \
  -d '{
    "email": "j.dupont@acme-ind.fr",
    "full_name": "Julien Dupont",
    "role": "manager",
    "status": "active",
    "job_title": "Responsable maintenance",
    "department": "Maintenance",
    "phone": "+33 1 23 45 67 90"
  }'
```

### Réponse et contrôle d'accès

```json
{ "client": "ACME", "processed": 1,
  "results": [{ "id": "…", "email": "j.dupont@acme-ind.fr", "action": "updated" }] }
```

- Scope `write` requis : une clé en lecture seule (par exemple `esn_nova01_…`) reçoit `403`.
- Une clé limitée à un client ne peut pas écrire sur un autre tenant (`403` / `409`).
- Chaque upsert est journalisé dans `audit_log` et visible dans **API & Audit → Synchronisation**.
- La mise à jour depuis l'interface web utilise `PATCH /api/v1/users/{id}` avec un jeton de session (JWT), pas une clé d'API.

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

## Maintenance

L'onglet **Admin > Maintenance** regroupe trois opérations réservées au profil **Admin ESN**, toutes journalisées dans l'audit.

### Mode démonstration

- endpoints : `GET /api/v1/admin/demo-mode` et `PUT /api/v1/admin/demo-mode` (`{"enabled": true|false}`), actions `admin.demo_mode` ;
- l'état est persisté dans `portal_settings` (clé `demo_mode`) et exposé publiquement via `GET /api/v1/portal-settings` ;
- un bandeau **« Mode démonstration »** est affiché en haut du portail lorsque l'option est active ;
- ce réglage **ne modifie pas les données** : la réinitialisation reste une action distincte.

### Sauvegarde et restauration

- `POST /api/v1/admin/backups` : crée un instantané logique JSON de toutes les tables métier dans `backups/` (action `admin.backup`) ;
- `GET /api/v1/admin/backups` : liste les sauvegardes disponibles (nom, taille, date) ;
- `GET /api/v1/admin/backups/{name}` : télécharge une sauvegarde (nom validé par expression régulière, pas de traversée de chemin) ;
- `POST /api/v1/admin/restore` avec `{"name": "backup_…json"}` : truncate des tables puis réinsertion des lignes dans une seule transaction, réalignement des séquences (action `admin.restore`).

La restauration remplace donc l'intégralité des données ; les sessions JWT en cours peuvent devenir invalides et l'utilisateur est invité à se reconnecter. Le dossier `backups/` n'est pas versionné.

### Réinitialisation du jeu de démonstration

- endpoint : `POST /api/v1/admin/reset-data` (action `admin.reset_data`) ;
- action : truncate de toutes les tables métier puis rechargement du seed (3 clients, 10 utilisateurs, parc, contrats, demandes, FAQ, webhooks, audit) ;
- les sessions JWT en cours sont invalidées et les jetons API reviennent aux valeurs de démonstration ; le branding et le mode démonstration (`portal_settings`) sont conservés.

## Déploiement et exécution

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py initdb --reset
.venv/bin/python manage.py run --port 8000
```

- Portail : `http://127.0.0.1:8000/`
- API docs : `http://127.0.0.1:8000/api/docs`
