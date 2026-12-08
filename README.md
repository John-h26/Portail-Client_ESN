# Portail Client ESN

Maquette fonctionnelle d'un portail client multi-tenant pour une ESN (Entreprise de Services du Numérique), construite à partir du cahier des charges et du mock fournis.

L'application est **100 % locale** : PostgreSQL 16 est embarqué via le paquet Python `pgserver`, l'interface est une SPA vanilla servie par FastAPI, sans framework frontend, sans CDN et sans service cloud.

## Sommaire

- [Fonctionnalités](#fonctionnalités)
- [Démarrage rapide](#démarrage-rapide)
- [Comptes de démonstration](#comptes-de-démonstration)
- [Profils et permissions](#profils-et-permissions)
- [Architecture](#architecture)
- [API d'ingestion](#api-dingestion)
- [Webhooks sortants](#webhooks-sortants)
- [Configuration](#configuration)
- [Commandes de gestion](#commandes-de-gestion)
- [Sécurité et limites de la maquette](#sécurité-et-limites-de-la-maquette)
- [Documentation technique](#documentation-technique)

## Fonctionnalités

- **Multi-tenant** : toutes les données sont cloisonnées par `client_id`. Un utilisateur ne voit que les clients auxquels il est rattaché ; un profil User ne voit que sa propre fiche, son matériel et ses demandes.
- **Tableau de bord** : KPI parc / utilisateurs / contrats / demandes, demandes récentes, alertes d'échéance et de consommation, activité d'audit.
- **Parc informatique** : recherche et filtres, fiche équipement, historique des mouvements, création/modification/suppression, exports CSV et Excel.
- **Abonnements, contrats et services managés** : licences SaaS/M365, contrats de support avec suivi de consommation, services managés.
- **Formulaires** : Onboarding, Demande spécifique et Offboarding, avec pré-remplissage du matériel et des licences de l'utilisateur sortant.
- **Suivi des demandes** : workflow de statuts, commentaires, pièces jointes, journal des événements.
- **Utilisateurs et RBAC** : annuaire filtrable, création/édition, profil complet, réinitialisation de mot de passe, archivage.
- **FAQ cliente** et **documentation ESN** intégrée.
- **API & Audit** (Admin ESN) : supervision technique, clés d'API, journal d'audit, endpoints webhook et file de livraison, journal de synchronisation.
- **Branding administrateur** : nom du portail et logo personnalisables depuis l'onglet Admin > Branding (profil Admin ESN uniquement), appliqués à l'écran de connexion et à la navigation.
- **Maintenance administrateur** : sauvegarde / restauration logique de la base (fichiers JSON dans `backups/`), mode démonstration avec bandeau, et réinitialisation du jeu de données — depuis Admin > Maintenance (Admin ESN uniquement).
- **API REST d'ingestion** authentifiée par clé Bearer (`esn_...`) avec upserts idempotents.
- **Webhooks sortants** signés HMAC-SHA256, worker asynchrone avec retries, simulateur PSA local.
- **MFA TOTP** implémentée sans dépendance externe, activable par politique.
- Interface **en français**, responsive, avec sidebar sombre, cartes KPI, badges, modales et tiroirs.

## Démarrage rapide

### Prérequis

- Python 3.12+
- Linux (ou macOS) avec accès en écriture au dossier du projet
- Aucun Node.js, aucun serveur PostgreSQL système : `pgserver` télécharge et embarque PostgreSQL 16 dans `pgdata/`

### Lancement

```bash
./run.sh
```

Ou manuellement :

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py initdb      # optionnel : crée et seed la base
.venv/bin/python manage.py run --port 8000
```

Puis ouvrir :

- Portail : <http://127.0.0.1:8000>
- Documentation OpenAPI / Swagger : <http://127.0.0.1:8000/api/docs>

Le premier lancement peut prendre quelques secondes (démarrage de PostgreSQL embarqué et chargement du jeu de démonstration).

## Comptes de démonstration

Mot de passe commun : **`Demo!2026`** — MFA désactivée par défaut sur la maquette.

| Compte | Profil | Périmètre |
| --- | --- | --- |
| `c.moreau@esn-services.fr` | Admin ESN | Tous les clients |
| `s.martin@acme-ind.fr` | Gestionnaire | Acme Industrie |
| `m.lefebvre@acme-ind.fr` | Gestionnaire lecture seule | Acme Industrie |
| `c.dubois@acme-ind.fr` | User | Acme Industrie |
| `l.bernard@novasante.fr` | Gestionnaire | Nova Santé |
| `e.petit@novasante.fr` | User | Nova Santé |
| `n.roux@kinetic-log.fr` | Gestionnaire lecture seule | Kinetic Logistique |
| `p.girard@groupe-acme.fr` | Gestionnaire | Acme Industrie + Nova Santé |

L'écran de connexion propose un bouton par compte pour pré-remplir le formulaire.

### Clés d'API de démonstration

| Clé | Périmètre | Scopes |
| --- | --- | --- |
| `esn_demo01_DemoTokenPortailESN2026` | Tous les clients | `read`, `write` |
| `esn_nova01_NovaReadOnlyToken2026` | Nova Santé | `read` |

## Profils et permissions

| Action | Admin ESN | Gestionnaire | Lecture seule | User |
| --- | :---: | :---: | :---: | :---: |
| Voir le tableau de bord | ✅ | ✅ | ✅ | ✅ (périmètre personnel) |
| Voir le parc / les utilisateurs | ✅ | ✅ | ✅ | ✅ (soi-même uniquement) |
| Ajouter un équipement | ✅ | ✅ | — | — |
| Modifier un équipement (statut / affectation pour le Gestionnaire) | ✅ | ✅ | — | — |
| Supprimer un équipement | ✅ | — | — | — |
| Voir les contrats et abonnements | ✅ | ✅ | ✅ | — |
| Créer contrats / abonnements / services | ✅ | — | — | — |
| Créer un utilisateur | ✅ | ✅ (hors Admin) | — | — |
| Voir / traiter les demandes | ✅ | ✅ | ✅ | ✅ (ses demandes) |
| Créer une demande | ✅ | ✅ | — | ✅ (demande spécifique) |
| Commenter / changer un statut / joindre | ✅ | ✅ | — | ✅ (ses demandes) |
| Consulter la FAQ | ✅ | ✅ | ✅ | ✅ |
| Documentation ESN (runbooks, API, sécurité) | ✅ | — | — | — |
| API & Audit | ✅ | — | — | — |

Les contrôles sont appliqués côté API (source de vérité) **et** reflétés dans l'interface.

## Architecture

```text
portail-client-esn/
├── manage.py              # CLI : initdb, seed, run, psql, stop
├── run.sh                 # Lancement simplifié
├── requirements.txt
├── db/schema.sql          # Schéma PostgreSQL, vues, triggers, index
├── app/
│   ├── main.py            # Application FastAPI, montage static, simulateur webhook
│   ├── config.py          # Configuration et libellés
│   ├── db.py              # Pool psycopg3
│   ├── security.py        # JWT, scrypt, RBAC, portée clients, audit
│   ├── seed.py            # Jeu de démonstration
│   ├── backup.py          # Sauvegarde / restauration logique JSON
│   ├── webhooks.py        # Enqueue + livraison signée HMAC
│   ├── worker.py          # Worker asynchrone de livraison
│   └── routers/           # auth, dashboard, clients, assets, users, contracts,
│                          # requests, faq, admin, ingestion
├── static/
│   ├── index.html         # Écran de connexion + shell + vues
│   ├── css/app.css
│   └── js/                # core.js, app.js, views-*.js (modules ES natifs)
├── storage/uploads/       # Pièces jointes des demandes
├── backups/               # Sauvegardes JSON locales (non versionnées)
└── pgdata/                # Instance PostgreSQL embarquée (non versionnée)
```

- **Backend** : Python 3.12, FastAPI, psycopg3 (pool), PyJWT, openpyxl.
- **Base** : PostgreSQL 16 embarqué, schéma relationnel avec vues (`v_assets`, `v_requests`, `v_contracts`).
- **Frontend** : HTML/CSS/JavaScript natifs, modules ES, aucun build.

## API d'ingestion

Authentification : en-tête `Authorization: Bearer esn_...`.

```bash
# Upsert d'un équipement (clé de réconciliation : serial_number)
curl -X POST http://127.0.0.1:8000/api/v1/clients/ACME/assets \
  -H "Authorization: Bearer esn_demo01_DemoTokenPortailESN2026" \
  -H "Content-Type: application/json" \
  -d '{
    "serial_number": "SN-DEMO-9001",
    "hostname": "PC-ACME-9001",
    "type": "laptop",
    "brand": "Dell",
    "model": "Latitude 5450",
    "status": "in_service"
  }'
```

Endpoints principaux :

- `POST /api/v1/clients/{code}/users`
- `POST /api/v1/clients/{code}/assets` (upsert par `serial_number`)
- `POST /api/v1/clients/{code}/subscriptions` (upsert par `vendor` + `label`)
- `POST /api/v1/clients/{code}/contracts` (upsert par `ref`)
- `GET|PATCH /api/v1/integration/requests/{ref}`

Les upserts sont journalisés dans l'audit et visibles dans **API & Audit → Synchronisation**. Une clé limitée à un client ne peut pas lire ni modifier un autre tenant (403).

## Webhooks sortants

Chaque changement de demande programmé peut déclencher les endpoints webhook actifs du client. Les livraisons sont signées :

```text
X-ESN-Event: request
X-ESN-Signature: sha256=<HMAC-SHA256(body, secret)>
```

Un simulateur PSA local est fourni : `POST /api/v1/dev/webhook-sink`. Les payloads reçus sont consultables dans **API & Audit → Webhooks**. Le worker réessaie automatiquement les livraisons en échec.

## Configuration

Le fichier `.env.local` est généré au premier lancement et ne doit pas être versionné.

| Variable | Défaut | Description |
| --- | --- | --- |
| `ENFORCE_MFA` | `false` | Impose la MFA aux profils Admin et Gestionnaire |
| `WEBHOOK_POLL_SECONDS` | `5` | Fréquence du worker de livraison |
| `WEBHOOK_MAX_ATTEMPTS` | `5` | Nombre maximal de tentatives |
| `JWT_TTL_HOURS` | `8` | Durée de vie des jetons |
| `MAX_UPLOAD_BYTES` | `10485760` | Taille maximale d'une pièce jointe |

Pour activer la MFA :

```bash
ENFORCE_MFA=true .venv/bin/python manage.py run --port 8000
```

La MFA s'active ensuite depuis le profil de l'utilisateur (secret TOTP généré côté serveur).

## Commandes de gestion

```bash
.venv/bin/python manage.py initdb            # Initialise la base si vide
.venv/bin/python manage.py initdb --reset    # Réinitialise et recharge le jeu de démo
.venv/bin/python manage.py seed --force      # Recharge les données de démonstration
.venv/bin/python manage.py run --port 8000   # Lance le portail
.venv/bin/python manage.py psql -c "SELECT ..."
.venv/bin/python manage.py stop              # Arrête PostgreSQL embarqué
```

## Sécurité et limites de la maquette

- Mots de passe hachés avec `scrypt` (stdlib), jetons JWT HS256, clés d'API stockées en SHA-256.
- Verrouillage temporaire après plusieurs échecs de connexion, limitation de tentatives, journal d'audit.
- Pièces jointes servies par une route authentifiée et contrôlée par tenant ; les téléchargements de l'interface passent par `fetch` avec le jeton Bearer.
- En-têtes de sécurité basiques (`X-Frame-Options`, `X-Content-Type-Options`, etc.).
- La maquette est prévue pour un usage local et une recette fonctionnelle. Pour une production : secrets externes, HTTPS, PostgreSQL dédié, stockage objet pour les pièces jointes, MFA obligatoire, sauvegardes et supervision.
- `pgdata/`, `.env.local` et les fichiers de `storage/uploads/` sont exclus du dépôt par `.gitignore`.

## Documentation technique

Voir [`docs/TECHNICAL.md`](./docs/TECHNICAL.md) pour l’architecture, l’API, la base et le déploiement.
