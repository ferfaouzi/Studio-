# Rapport — Phase 1 : architecture, dépôt, structure, base de données

Date : 19/12/2026 · Version : 0.1.0

## Livré

- Architecture cible avec diagrammes : [ARCHITECTURE.md](ARCHITECTURE.md)
- Choix techniques et limites : [DECISIONS.md](DECISIONS.md)
- Structure complète du dépôt (22 dossiers prévus par le cahier des charges)
- Backend FastAPI : configuration, sécurité, santé réelle, mode invité, CRUD projets
- 21 entités en base, migration Alembic initiale (PostgreSQL et SQLite)
- Docker Compose (API + PostgreSQL + Redis), Dockerfile non-root
- CI GitHub Actions : lint, format, tests sur PostgreSQL et Redis réels, contrôle des migrations

## Endpoints disponibles

| Méthode | Chemin | Rôle |
|---|---|---|
| GET | /api/v1/admin/health | vérifie réellement PostgreSQL et Redis |
| POST | /api/v1/devices/register | enregistre un appareil invité, sans compte |
| POST | /api/v1/devices/token | renouvelle le jeton avec le secret d'appareil |
| GET | /api/v1/devices/me | profil de l'invité |
| GET/POST | /api/v1/projects | liste paginée / création |
| GET/PATCH/DELETE | /api/v1/projects/{id} | lecture / modification / suppression confirmée |
| GET | /api/v1/docs | documentation OpenAPI |

## Vérifications réellement exécutées

Environnement : Python 3.13.18, PostgreSQL 16.15, Redis 7.0.15.

- `pytest -W error` : **16 réussis, 0 échec, 0 avertissement**
- `alembic upgrade head` → `downgrade base` → `upgrade head` sur PostgreSQL : OK
- Même aller-retour sur SQLite : OK
- `alembic check` : aucune différence entre modèles et migrations
- `ruff check` et `ruff format --check` : OK
- Serveur uvicorn lancé, `/admin/health` a répondu `ok` (base 17 ms, Redis 2 ms), un appareil
  invité a été enregistré par HTTP
- `docker compose config` : fichier valide

Tests :

- `tests/test_api.py::test_health_reports_real_dependencies` ✅
- `tests/test_api.py::test_guest_registration_without_account` ✅
- `tests/test_api.py::test_installation_id_cannot_be_taken_over` ✅
- `tests/test_api.py::test_token_refresh_requires_secret` ✅
- `tests/test_api.py::test_unauthenticated_and_forged_tokens_rejected` ✅
- `tests/test_api.py::test_project_crud_and_ownership_isolation` ✅
- `tests/test_api.py::test_validation_and_pagination` ✅
- `tests/test_api.py::test_openapi_is_served` ✅
- `tests/test_migrations.py::test_all_21_entities_exist` ✅
- `tests/test_migrations.py::test_migrations_match_models` ✅
- `tests/test_migrations.py::test_every_foreign_key_column_is_indexed` ✅
- `tests/test_migrations.py::test_sqlite_local_store_migrates` ✅
- `tests/test_models.py::test_uuid_ids_and_cascade` ✅
- `tests/test_models.py::test_status_check_constraint_rejects_unknown_values` ✅
- `tests/test_models.py::test_provider_api_key_encrypted_at_rest` ✅
- `tests/test_models.py::test_capabilities_and_messages` ✅


## Corrigé pendant la phase

- Le test d'index a trouvé 20 clés étrangères sans index (suppressions en cascade lentes) :
  toutes indexées.
- La migration générée importait le type chiffré de l'application : remplacée par `String`
  (le chiffrement se fait dans l'ORM), sinon la migration plantait.
- Une connexion PostgreSQL restait ouverte après les migrations : corrigé dans `alembic/env.py`.

## Non vérifié ici

- Lancement réel de `docker compose up` : Docker n'est pas disponible dans cette session.
- La CI GitHub Actions s'exécutera au premier push.

## Phase 2 (suivante)

Socle backend complet et AI Gateway : adaptateurs fournisseurs, découverte des modèles,
routage, repli, délais, coût, limites de débit, santé des fournisseurs, `/assistant/chat`
et `/assistant/stream` en SSE, interface d'administration des fournisseurs.
