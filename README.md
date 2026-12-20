# ALL-IN-ONE AI STUDIO 2027

Plateforme d'IA universelle : Android, Windows, Web, backend FastAPI, moteur d'exécution
autonome. Développement par phases ; rapports des phases [1](docs/PHASE1_REPORT.md), [2](docs/PHASE2_REPORT.md), [3](docs/PHASE3_REPORT.md), [4](docs/PHASE4_REPORT.md), [5](docs/PHASE5_REPORT.md).

## État

| Phase | Contenu | État |
|---|---|---|
| 1 | Architecture, dépôt, structure, base de données | ✅ terminée |
| 2 | Socle backend et AI Gateway | ✅ terminée |
| 3 | Moteur d'exécution autonome et sandbox | ✅ terminée |
| 4 | Interface Android et mode invité | ✅ terminée |
| 5 | Assistant central et conversations (+ correction du mode hors ligne) | ✅ terminée |
| 6–12 | Projets et fichiers, studios, Windows, Web, mise en production | à venir |

## Utiliser l'app

1. Téléchargez l'APK depuis la dernière [Release](https://github.com/ferfaouzi/Studio-/releases/latest) et installez-le.
2. Ouvrez l'app, écrivez votre demande. Elle se connecte toute seule au serveur Cloud.

Mise en ligne du serveur : voir [DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Démarrer (développement)

Avec Docker :

```bash
cp .env.example .env   # remplir STUDIO_JWT_SECRET et STUDIO_ENCRYPTION_KEY
docker compose up --build   # API + worker d'exécution + PostgreSQL + Redis
# http://localhost:8000/api/v1/docs
```

Sans Docker (PostgreSQL et Redis installés) :

```bash
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
uv run celery -A app.worker worker   # ou STUDIO_EXECUTION_INLINE=true sans worker
uv run pytest
```

## Structure

```
backend/          API FastAPI (monolithe modulaire), modèles, migrations, tests
android/          app Flutter (phase 4)
windows/          Flutter Desktop + Worker local (phase 10)
web/              Next.js (phase 11)
ai_gateway/ ai_providers/ agents/ execution_engine/ sandbox/ local_models/
database/ storage/ tests/ scripts/ deployment/ docs/
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Décisions techniques](docs/DECISIONS.md)
- [AI Gateway : configuration des fournisseurs](docs/AI_GATEWAY.md)

Aucune clé d'API n'est jamais incluse dans ce dépôt ni dans les applications clientes.
