# Décisions techniques

Versions figées dans `backend/uv.lock`, vérifiées sur PyPI le 19/12/2026.

| Sujet | Choix | Raison |
|---|---|---|
| Backend | Python 3.13, FastAPI 0.168, SQLAlchemy 2.1, Alembic 1.20, Pydantic 2.14 | écosystème IA, typage, OpenAPI natif |
| Base serveur | PostgreSQL 16 | JSONB, contraintes, testé localement en 16.15 |
| Base locale | SQLite (mêmes migrations, mode batch) | hors ligne sur Android/Windows |
| File / cache | Redis 7 | Celery en phase 3 |
| Android | Flutter + Dart | demandé ; partage du code UI avec Windows |
| Windows | **Flutter Desktop** (pas Tauri) | même base de code que l'app Android ; le Worker local est un service Python séparé, donc Tauri n'apporte rien de plus |
| Web | Next.js + TypeScript | demandé |
| Auth invité | appareil + secret haché + JWT | pas de compte obligatoire, révocable par appareil |
| Chiffrement colonnes | Fernet (cryptography 51) | simple, authentifié ; rotation via MultiFernet plus tard |
| Outillage | uv, ruff, pytest | rapide, reproductible |
| App mobile | Flutter 3.50.3, provider, sqflite, flutter_secure_storage, http | état simple, SQLite hors ligne, Keystore pour le jeton ; le code vit dans `android/` et recevra la plateforme Windows en phase 10 |
| Signature APK | clé debug pour l'instant | aucune clé de publication n'existe ; une clé release (hors dépôt, secret CI) sera ajoutée avant toute distribution |

## Limites connues, dites honnêtement

- Docker ne tourne pas dans l'environnement de développement de cette session : le
  `docker-compose.yml` est validé syntaxiquement (`docker compose config`) mais pas lancé ici.
  PostgreSQL et Redis tournent en natif et les tests les utilisent réellement.
- La génération vidéo et musicale dépend des fournisseurs connectés ; l'interface n'affichera
  que les capacités vérifiées (`provider_capabilities.verified`).
- Compiler un APK exige le SDK Android dans l'image de build (phase 3/7) ; un EXE Windows exige
  un hôte Windows (Worker local ou runner CI Windows).
