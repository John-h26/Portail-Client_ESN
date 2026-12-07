"""Jeu de données de démonstration (idempotent, réinitialisable)."""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from .security import hash_password

DEMO_PASSWORD = "Demo!2026"
DEMO_TOKEN = "esn_demo01_DemoTokenPortailESN2026"
DEMO_TOKEN_NOVA = "esn_nova01_NovaReadOnlyToken2026"

TABLES_TO_TRUNCATE = [
    "webhook_received", "webhook_deliveries", "webhook_endpoints",
    "request_attachments", "request_events", "requests",
    "user_licenses", "managed_services", "support_contracts", "subscriptions",
    "asset_movements", "assets", "audit_log", "api_tokens",
    "faq_entries", "user_clients", "users", "clients",
]


def _now(days: float = 0, hours: float = 0) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=days, hours=hours)


def reset(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("TRUNCATE " + ", ".join(TABLES_TO_TRUNCATE) + " RESTART IDENTITY CASCADE")
        cur.execute("ALTER SEQUENCE request_ref_seq RESTART WITH 205")


def seed(conn) -> dict:
    pwd = hash_password(DEMO_PASSWORD)

    with conn.cursor() as cur:
        # ------------------------------------------------------------------
        # Clients
        # ------------------------------------------------------------------
        clients: dict[str, str] = {}
        for code, name in [
            ("ACME", "Acme Industrie"),
            ("NOVA", "Nova Santé"),
            ("KINETIC", "Kinetic Logistique"),
        ]:
            cur.execute("INSERT INTO clients (code, name) VALUES (%s,%s) RETURNING id::text", (code, name))
            clients[code] = cur.fetchone()["id"]

        # ------------------------------------------------------------------
        # Utilisateurs
        # ------------------------------------------------------------------
        users: dict[str, str] = {}

        def add_user(email, full_name, role, client_code=None, *, status="active",
                     job_title=None, department=None, manager_name=None, phone=None,
                     matricule=None, last_login=None, extra_clients=()):
            cur.execute(
                """
                INSERT INTO users (email, full_name, password_hash, role, status, primary_client_id,
                                   job_title, department, manager_name, phone, matricule, last_login_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id::text
                """,
                (email.lower(), full_name, pwd, role, status,
                 clients.get(client_code) if client_code else None,
                 job_title, department, manager_name, phone, matricule, last_login),
            )
            user_id = cur.fetchone()["id"]
            users[email.lower()] = user_id
            scopes = {client_code} if client_code else set()
            scopes.update(extra_clients)
            for code in scopes:
                cur.execute(
                    "INSERT INTO user_clients (user_id, client_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (user_id, clients[code]),
                )
            return user_id

        add_user("c.moreau@esn-services.fr", "Claire Moreau", "admin", None,
                 job_title="Directrice des opérations", department="ESN — Direction",
                 phone="04 72 00 11 22", matricule="ESN-0001", last_login=_now(hours=-1))
        add_user("s.martin@acme-ind.fr", "Sophie Martin", "manager", "ACME",
                 job_title="Responsable informatique", department="DSI",
                 phone="04 78 12 34 56", matricule="ACME-1042", last_login=_now(hours=-2))
        add_user("m.lefebvre@acme-ind.fr", "Marc Lefebvre", "viewer", "ACME",
                 job_title="Contrôleur de gestion", department="Finance",
                 phone="04 78 12 34 60", matricule="ACME-1043", last_login=_now(days=-1))
        add_user("c.dubois@acme-ind.fr", "Claire Dubois", "user", "ACME",
                 job_title="Assistante de direction", department="Direction générale",
                 phone="04 78 12 34 61", matricule="ACME-1044", last_login=_now(hours=-5))
        add_user("t.mercier@acme-ind.fr", "Thomas Mercier", "user", "ACME",
                 job_title="Ingénieur méthodes", department="Production",
                 matricule="ACME-1045", last_login=_now(days=-2))
        add_user("l.bernard@novasante.fr", "Dr. Lucas Bernard", "manager", "NOVA",
                 job_title="Directeur des systèmes d'information", department="DSI Santé",
                 phone="05 56 20 40 10", matricule="NOVA-2001", last_login=_now(hours=-3))
        add_user("e.petit@novasante.fr", "Emma Petit", "user", "NOVA",
                 job_title="Chargée de communication", department="Communication",
                 matricule="NOVA-2015", last_login=_now(days=-1))
        add_user("n.roux@kinetic-log.fr", "Nicolas Roux", "viewer", "KINETIC",
                 job_title="Responsable achats", department="Supply chain",
                 matricule="KIN-3100", last_login=_now(days=-2))
        add_user("a.rousseau@kinetic-log.fr", "Amélie Rousseau", "user", "KINETIC",
                 job_title="Coordinatrice transport", department="Exploitation",
                 matricule="KIN-3112", last_login=_now(hours=-8))
        add_user("p.girard@groupe-acme.fr", "Paul Girard", "manager", "ACME",
                 job_title="DSI Groupe", department="Direction des systèmes d'information",
                 phone="04 78 12 00 00", matricule="GRP-0007",
                 last_login=_now(hours=-6), extra_clients=("NOVA",))
        add_user("a.leroy@kinetic-log.fr", "Antoine Leroy", "user", "KINETIC",
                 status="archived", job_title="Chef d'équipe logistique", department="Exploitation",
                 matricule="KIN-3005", last_login=_now(days=-40))

        # ------------------------------------------------------------------
        # Parc informatique
        # ------------------------------------------------------------------
        assets: dict[str, str] = {}

        def add_asset(client_code, serial, hostname, type_, brand, model, os_, purchase, warranty,
                      status, user_email=None, checkin_hours=2):
            cur.execute(
                """
                INSERT INTO assets (client_id, serial_number, hostname, type, brand, model, os,
                                    purchase_date, warranty_end, status, assigned_user_id, last_checkin_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id::text
                """,
                (clients[client_code], serial, hostname, type_, brand, model, os_, purchase, warranty,
                 status, users.get(user_email) if user_email else None, _now(hours=-checkin_hours)),
            )
            asset_id = cur.fetchone()["id"]
            assets[hostname] = asset_id
            if user_email:
                cur.execute(
                    """
                    INSERT INTO asset_movements (asset_id, user_id, action, note, actor_email, occurred_at)
                    VALUES (%s,%s,'assigned',%s,'seed@esn-services.fr',%s)
                    """,
                    (asset_id, users[user_email], "Affectation initiale", _now(days=-120)),
                )
            return asset_id

        add_asset("ACME", "SN-88412A", "PC-ACME-01", "laptop", "Dell", "Latitude 5440",
                  "Windows 11 Pro 24H2", date(2024, 11, 15), date(2027, 11, 15), "in_service",
                  "s.martin@acme-ind.fr", 1)
        add_asset("ACME", "SN-88413B", "PC-ACME-02", "laptop", "Dell", "Latitude 5440",
                  "Windows 11 Pro 24H2", date(2024, 11, 15), date(2027, 11, 15), "in_service",
                  "m.lefebvre@acme-ind.fr", 3)
        add_asset("ACME", "SN-55210C", "PC-ACME-03", "laptop", "Lenovo", "ThinkPad T14 Gen 4",
                  "Windows 11 Pro 23H2", date(2023, 12, 28), date(2026, 12, 28), "in_service",
                  "c.dubois@acme-ind.fr", 6)
        add_asset("ACME", "CZC31904K", "DT-ACME-01", "desktop", "HP", "EliteDesk 800 G9",
                  "Windows 11 Pro 24H2", date(2025, 3, 10), date(2028, 3, 10), "in_stock", None, 48)
        add_asset("ACME", "C02X9912MD", "MBP-ACME-04", "mac", "Apple", "MacBook Air M2 13\"",
                  "macOS Sonoma 14.5", date(2024, 6, 20), date(2027, 6, 20), "in_service",
                  "t.mercier@acme-ind.fr", 4)
        add_asset("ACME", "F2LZ88109P", "MOB-ACME-05", "mobile", "Apple", "iPhone 14",
                  "iOS 17.5", date(2024, 6, 20), date(2027, 6, 20), "in_service",
                  "s.martin@acme-ind.fr", 2)

        add_asset("NOVA", "C02X9912ND", "MBP-NOVA-01", "mac", "Apple", "MacBook Pro 14 M3",
                  "macOS Sonoma 14.6", date(2024, 6, 20), date(2027, 6, 20), "in_service",
                  "l.bernard@novasante.fr", 2)
        add_asset("NOVA", "F2LZ88110Q", "MOB-NOVA-02", "mobile", "Apple", "iPhone 15 Pro",
                  "iOS 17.6", date(2024, 6, 20), date(2027, 6, 20), "in_service",
                  "e.petit@novasante.fr", 7)
        add_asset("NOVA", "SN-66120N", "PC-NOVA-03", "laptop", "HP", "ProBook 450 G10",
                  "Windows 11 Pro 24H2", date(2025, 1, 12), date(2028, 1, 12), "in_service",
                  "e.petit@novasante.fr", 5)

        add_asset("KINETIC", "PF49201A", "PC-KIN-01", "laptop", "Lenovo", "ThinkPad P16s Gen 2",
                  "Windows 11 Pro 24H2", date(2024, 9, 1), date(2027, 9, 1), "in_repair",
                  "n.roux@kinetic-log.fr", 26)
        add_asset("KINETIC", "SN-77401R", "DT-KIN-02", "desktop", "Dell", "OptiPlex 7010",
                  "Windows 11 Pro 24H2", date(2025, 2, 14), date(2028, 2, 14), "in_stock", None, 72)
        add_asset("KINETIC", "RF8X2201KK", "MOB-KIN-03", "mobile", "Samsung", "Galaxy S24",
                  "Android 14", date(2024, 10, 3), date(2027, 10, 3), "in_service",
                  "a.rousseau@kinetic-log.fr", 9)
        add_asset("KINETIC", "SN-90112K", "PC-KIN-04", "laptop", "HP", "EliteBook 840 G9",
                  "Windows 11 Pro 23H2", date(2023, 5, 2), date(2026, 5, 2), "returned", None, 960)
        cur.execute(
            "INSERT INTO asset_movements (asset_id, user_id, action, note, actor_email, occurred_at) VALUES (%s,%s,'unassigned',%s,%s,%s)",
            (assets["PC-KIN-04"], users["a.leroy@kinetic-log.fr"], "Restitution matériel — offboarding",
             "seed@esn-services.fr", _now(days=-7)),
        )

        # ------------------------------------------------------------------
        # Abonnements & licences
        # ------------------------------------------------------------------
        subs: dict[str, str] = {}

        def add_sub(client_code, vendor, label, subscribed, assigned, renewal, status="active"):
            cur.execute(
                """
                INSERT INTO subscriptions (client_id, vendor, label, quantity_subscribed, quantity_assigned,
                                           renewal_date, status)
                VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id::text
                """,
                (clients[client_code], vendor, label, subscribed, assigned, renewal, status),
            )
            sub_id = cur.fetchone()["id"]
            subs[f"{client_code}:{label}"] = sub_id
            return sub_id

        add_sub("ACME", "Microsoft", "Microsoft 365 Business Premium", 40, 34, date(2027, 3, 1))
        add_sub("ACME", "Adobe", "Adobe Creative Cloud", 5, 3, date(2027, 1, 15))
        add_sub("NOVA", "Microsoft", "Microsoft 365 Business Standard", 25, 22, date(2027, 4, 15))
        add_sub("NOVA", "SentinelOne", "Protection Endpoint Managée", 30, 28, date(2027, 2, 1))
        add_sub("KINETIC", "Lucca", "Suite Visio & Gestion Parc SaaS", 15, 14, date(2027, 1, 31))
        add_sub("KINETIC", "Microsoft", "Microsoft 365 Business Basic", 20, 18, date(2027, 5, 20))

        for email, sub_client, sub_label in [
            ("s.martin@acme-ind.fr", "ACME", "Microsoft 365 Business Premium"),
            ("m.lefebvre@acme-ind.fr", "ACME", "Microsoft 365 Business Premium"),
            ("c.dubois@acme-ind.fr", "ACME", "Microsoft 365 Business Premium"),
            ("t.mercier@acme-ind.fr", "ACME", "Microsoft 365 Business Premium"),
            ("s.martin@acme-ind.fr", "ACME", "Adobe Creative Cloud"),
            ("l.bernard@novasante.fr", "NOVA", "Microsoft 365 Business Standard"),
            ("e.petit@novasante.fr", "NOVA", "Microsoft 365 Business Standard"),
            ("l.bernard@novasante.fr", "NOVA", "Protection Endpoint Managée"),
            ("e.petit@novasante.fr", "NOVA", "Protection Endpoint Managée"),
            ("n.roux@kinetic-log.fr", "KINETIC", "Suite Visio & Gestion Parc SaaS"),
            ("a.rousseau@kinetic-log.fr", "KINETIC", "Microsoft 365 Business Basic"),
        ]:
            sub_id = subs[f"{sub_client}:{sub_label}"]
            cur.execute(
                "INSERT INTO user_licenses (user_id, subscription_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (users[email], sub_id),
            )

        # ------------------------------------------------------------------
        # Services managés
        # ------------------------------------------------------------------
        for client_code, name, scope, sla in [
            ("ACME", "Supervision & Patch Management", "Postes & serveurs", "8h / 5j"),
            ("ACME", "Filtrage messagerie & EDR", "Messagerie & endpoints", "4h / 7j"),
            ("NOVA", "Sauvegarde Cloud Externalisée", "Messagerie & données", "4h / 7j"),
            ("KINETIC", "Protection Endpoint Managée", "Parc complet", "8h / 5j"),
        ]:
            cur.execute(
                "INSERT INTO managed_services (client_id, name, scope, sla) VALUES (%s,%s,%s,%s)",
                (clients[client_code], name, scope, sla),
            )

        # ------------------------------------------------------------------
        # Contrats de support
        # ------------------------------------------------------------------
        def add_contract(client_code, ref, label, type_, start, end, included, consumed, unit,
                         notice=30, status="active"):
            cur.execute(
                """
                INSERT INTO support_contracts (client_id, ref, label, contract_type, starts_on, ends_on,
                                               notice_days, included_quantity, consumed_quantity, unit, status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (clients[client_code], ref, label, type_, start, end, notice, included, consumed, unit, status),
            )

        add_contract("ACME", "CTR-ACME-2026", "Carnet d'heures Support N1/N2", "hours_pack",
                     date(2026, 1, 1), date(2026, 12, 31), 50, 16, "h")
        add_contract("ACME", "CTR-ACME-REGIE", "Régie projets Cloud & Infrastructure", "regie",
                     date(2026, 3, 1), date(2027, 2, 28), 20, 18, "h")
        add_contract("NOVA", "CTR-NOVA-2026", "Pack Tickets Assistance Utilisateurs", "tickets_pack",
                     date(2026, 7, 1), date(2027, 6, 30), 40, 18, "tickets")
        add_contract("KINETIC", "CTR-KINETIC-2026", "Carnet d'heures Infogérance & Projets", "hours_pack",
                     date(2026, 4, 1), date(2027, 3, 31), 30, 9, "h")

        # ------------------------------------------------------------------
        # Demandes & workflow
        # ------------------------------------------------------------------
        def add_request(ref, client_code, type_, status, priority, subject, description, payload,
                        created_by_email, target_user_email=None, created_at=None,
                        psa_ref=None, events=None):
            cur.execute(
                """
                INSERT INTO requests (ref, client_id, type, status, priority, subject, description, payload,
                                      target_user_id, created_by, psa_ticket_ref, created_at, updated_at, closed_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id::text
                """,
                (ref, clients[client_code], type_, status, priority, subject, description, Jsonb(payload),
                 users.get(target_user_email) if target_user_email else None,
                 users[created_by_email], psa_ref, created_at or _now(days=-1),
                 created_at or _now(days=-1),
                 (created_at or _now(days=-1)) if status == "closed" else None),
            )
            request_id = cur.fetchone()["id"]
            for i, (s_from, s_to, comment, actor_email, offset) in enumerate(events or []):
                cur.execute(
                    """
                    INSERT INTO request_events (request_id, status_from, status_to, comment, actor_id, actor_email, created_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (request_id, s_from, s_to, comment, users.get(actor_email),
                     actor_email, (created_at or _now(days=-1)) + timedelta(hours=offset)),
                )
            return request_id

        onboarding_payload = {
            "full_name": "Julien Faure",
            "email": "j.faure@acme-ind.fr",
            "phone": "06 45 12 88 30",
            "arrival_date": "2026-12-18",
            "site": "Site de Lyon — Bâtiment B",
            "job_title": "Chef de projet industrialisation",
            "department": "Production",
            "manager_name": "Sophie Martin",
            "equipment": "PC Portable Standard",
            "equipment_options": ["Écran 27 pouces", "Station d'accueil USB-C"],
            "license": "Microsoft 365 Business Premium",
            "access_groups": ["Partage Production", "Teams Direction"],
            "notes": "Accès ERP SAP en lecture, badge bâtiment B à programmer.",
        }
        add_request(
            "DEM-204", "ACME", "onboarding", "in_progress", "normal",
            "Onboarding — Julien Faure",
            "Arrivée au 18/12/2026 — PC Portable Standard, écran et station d'accueil.",
            onboarding_payload, "s.martin@acme-ind.fr", created_at=_now(days=-3, hours=-2),
            events=[
                (None, "submitted", "Demande créée via le portail", "s.martin@acme-ind.fr", 0.2),
                ("submitted", "in_progress", "Prise en charge par l'équipe ESN", "c.moreau@esn-services.fr", 20),
            ],
        )

        specific_payload = {
            "category": "modification_droits",
            "urgency": "high",
            "deadline": "2026-12-12",
            "description": "Ouverture du dossier partagé « Radiologie » en lecture/écriture pour Emma Petit "
                           "et le service communication, avec lien Teams associé.",
            "target_user_id": users["e.petit@novasante.fr"],
            "target_user_name": "Emma Petit",
        }
        add_request(
            "DEM-203", "NOVA", "specific", "in_progress", "high",
            "Ouverture accès dossier partagé Radiologie",
            specific_payload["description"], specific_payload, "l.bernard@novasante.fr",
            target_user_email="e.petit@novasante.fr", created_at=_now(days=-2, hours=-5),
            events=[
                (None, "submitted", "Demande créée via le portail", "l.bernard@novasante.fr", 0.2),
                ("submitted", "in_progress", "Vérification des habilitations en cours", "c.moreau@esn-services.fr", 8),
            ],
        )

        offboarding_payload = {
            "user_id": users["a.leroy@kinetic-log.fr"],
            "effective_date": "2026-11-30",
            "cut_off_time": "18:00",
            "transfer_to": "Nicolas Roux",
            "email_forward": True,
            "absence_message": "Antoine Leroy a quitté l'entreprise. Merci de contacter Nicolas Roux.",
            "equipment_return": "Remise au référent interne",
            "notes": "Restitution du PC-KIN-04 et du badge d'accès entrepôt.",
            "assigned_assets": [{"hostname": "PC-KIN-04", "serial_number": "SN-90112K", "model": "HP EliteBook 840 G9"}],
            "active_licenses": ["Microsoft 365 Business Basic"],
        }
        add_request(
            "DEM-202", "KINETIC", "offboarding", "closed", "normal",
            "Offboarding — Antoine Leroy",
            "Départ au 30/11/2026 — restitution PC-KIN-04, transfert messagerie vers Nicolas Roux.",
            offboarding_payload, "n.roux@kinetic-log.fr", target_user_email="a.leroy@kinetic-log.fr",
            created_at=_now(days=-12), psa_ref="PSA-8814",
            events=[
                (None, "submitted", "Demande créée via le portail", "n.roux@kinetic-log.fr", 0.2),
                ("submitted", "in_progress", "Prise en charge", "c.moreau@esn-services.fr", 3),
                ("in_progress", "closed", "Compte désactivé, matériel restitué", "c.moreau@esn-services.fr", 48),
            ],
        )

        add_request(
            "DEM-205", "ACME", "specific", "submitted", "normal",
            "Installation Adobe Acrobat Pro",
            "Besoin d'Acrobat Pro pour la préparation des dossiers de direction (édition PDF et signatures).",
            {
                "category": "logiciel",
                "urgency": "normal",
                "deadline": "2026-12-15",
                "description": "Installation d'Adobe Acrobat Pro sur le poste PC-ACME-03.",
                "target_user_name": "Claire Dubois",
                "target_asset_id": assets["PC-ACME-03"],
            },
            "c.dubois@acme-ind.fr", created_at=_now(hours=-6),
            events=[(None, "submitted", "Demande créée via le portail", "c.dubois@acme-ind.fr", 0.1)],
        )

        add_request(
            "DEM-206", "ACME", "specific", "waiting_client", "normal",
            "Ajout de 5 licences Microsoft 365",
            "Extension du parc de licences pour l'arrivée de deux alternants et de trois commerciaux.",
            {
                "category": "licence",
                "urgency": "normal",
                "deadline": "2026-12-20",
                "description": "Passage de 34 à 39 licences Business Premium, facturation au prorata.",
            },
            "s.martin@acme-ind.fr", created_at=_now(days=-5),
            events=[
                (None, "submitted", "Demande créée via le portail", "s.martin@acme-ind.fr", 0.2),
                ("submitted", "in_progress", "Devis en préparation", "c.moreau@esn-services.fr", 6),
                ("in_progress", "waiting_client", "Devis envoyé, validation client attendue", "c.moreau@esn-services.fr", 30),
            ],
        )

        cur.execute("SELECT setval('request_ref_seq', 207, false)")

        # ------------------------------------------------------------------
        # FAQ
        # ------------------------------------------------------------------
        faqs = [
            ("Parc & Matériel", "Comment sont mises à jour les informations de notre parc informatique ?",
             "Les données proviennent de la base PostgreSQL alimentée en continu par le serveur d'ingestion "
             "externe (RMM / MDM / annuaire). Le portail ne fait aucune écriture directe depuis le navigateur : "
             "il consulte une API sécurisée, cloisonnée par client.", 1),
            ("Parc & Matériel", "Que signifie le statut « En réparation » ?",
             "L'équipement est pris en charge par l'atelier ou le constructeur. Il reste rattaché à son "
             "utilisateur et réapparaîtra « En service » dès la clôture de l'intervention.", 2),
            ("Abonnements & Contrats", "Où consulter le solde d'heures ou de tickets de notre contrat ?",
             "La rubrique « Abonnements & Contrats » affiche pour chaque contrat le volume inclus, la "
             "consommation en cours, le solde restant et la date d'échéance.", 3),
            ("Abonnements & Contrats", "Comment sont gérées les licences Microsoft 365 ?",
             "Les quantités souscrites et attribuées sont synchronisées depuis Microsoft 365. Une alerte "
             "apparaît lorsque le taux d'attribution dépasse 90 % ou à l'approche du renouvellement.", 4),
            ("Onboarding & Offboarding", "Comment préparer l'arrivée d'un collaborateur ?",
             "Utilisez le formulaire Onboarding : identité, date d'arrivée, site, matériel souhaité et accès. "
             "La demande est transmise au PSA de l'ESN et suit son cycle de vie dans le portail.", 5),
            ("Onboarding & Offboarding", "Comment fonctionne le pré-remplissage de l'offboarding ?",
             "Sélectionnez le collaborateur : son matériel affecté et ses licences actives sont récupérés "
             "automatiquement depuis la base pour préparer la restitution et la coupure des accès.", 6),
            ("Comptes & Sécurité", "Quelle est la différence entre Gestionnaire, lecture seule et User ?",
             "Le Gestionnaire administre les comptes de son périmètre et soumet les demandes. Le profil "
             "lecture seule consulte sans modifier. Le profil User n'accède qu'à sa fiche, son matériel et "
             "ses propres demandes spécifiques.", 7),
            ("Comptes & Sécurité", "Comment est garantie l'étanchéité entre clients ?",
             "Chaque requête est filtrée côté serveur sur le ou les clients rattachés au compte. Un "
             "identifiant de client hors périmètre est systématiquement refusé, et chaque action critique "
             "est journalisée dans le journal d'audit.", 8),
        ]
        for category, question, answer, position in faqs:
            cur.execute(
                "INSERT INTO faq_entries (category, question, answer, position) VALUES (%s,%s,%s,%s)",
                (category, question, answer, position),
            )

        # ------------------------------------------------------------------
        # Endpoint webhook (simulateur PSA local)
        # ------------------------------------------------------------------
        cur.execute(
            """
            INSERT INTO webhook_endpoints (client_id, label, url, secret)
            VALUES (NULL, 'Simulateur PSA local', 'http://127.0.0.1:8000/api/v1/dev/webhook-sink',
                    'demo-webhook-secret-esn-2026')
            """
        )

        # ------------------------------------------------------------------
        # Clés d'API de démonstration
        # ------------------------------------------------------------------
        for token, label, client_code, scopes in [
            (DEMO_TOKEN, "Connecteur RMM / PSA (démo)", None, ["read", "write"]),
            (DEMO_TOKEN_NOVA, "Connecteur Nova Santé (lecture seule)", "NOVA", ["read"]),
        ]:
            prefix = token.split("_")[1]
            cur.execute(
                """
                INSERT INTO api_tokens (client_id, label, token_prefix, token_hash, scopes, created_by)
                VALUES (%s,%s,%s,%s,%s,%s)
                """,
                (clients.get(client_code) if client_code else None, label, prefix,
                 hashlib.sha256(token.encode()).hexdigest(), scopes, users["c.moreau@esn-services.fr"]),
            )

        # ------------------------------------------------------------------
        # Journal d'audit initial (activité récente)
        # ------------------------------------------------------------------
        audit_rows = [
            ("asset.upsert", "api:Connecteur RMM / PSA (démo)", clients["ACME"], "asset", assets["PC-ACME-01"],
             {"serial_number": "SN-88412A", "source": "RMM"}, _now(hours=-4)),
            ("user.update", "s.martin@acme-ind.fr", clients["ACME"], "user", users["t.mercier@acme-ind.fr"],
             {"changes": {"department": "Production"}}, _now(hours=-9)),
            ("contract.update", "api:Connecteur RMM / PSA (démo)", clients["KINETIC"], "contract",
             "CTR-KINETIC-2026", {"consumed_quantity": 9}, _now(days=-1)),
            ("request.status_changed", "c.moreau@esn-services.fr", clients["NOVA"], "request", "DEM-203",
             {"from": "submitted", "to": "in_progress"}, _now(days=-2)),
        ]
        for action, actor, client_id, resource_type, resource_id, details, when in audit_rows:
            cur.execute(
                """
                INSERT INTO audit_log (occurred_at, actor_type, actor_id, actor_email, client_id, action,
                                       resource_type, resource_id, details, ip)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (when, "api" if actor.startswith("api:") else "user", None, actor, client_id, action,
                 resource_type, str(resource_id), Jsonb(details), "127.0.0.1"),
            )

    return {"password": DEMO_PASSWORD, "token": DEMO_TOKEN, "token_nova": DEMO_TOKEN_NOVA}
