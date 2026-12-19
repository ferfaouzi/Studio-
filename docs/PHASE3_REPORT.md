# Rapport — Phase 3 : moteur d'exécution autonome et sandbox

Date : 19/12/2026 · Version : 0.3.0

## Livré

- **Sandbox** (`backend/app/execution/sandbox.py`), deux backends, une interface :
  - `LocalSandbox` : nouvel espace de noms réseau (aucun réseau sauf pour l'installation des
    dépendances), utilisateur non privilégié (uid 65534), limites CPU, mémoire, taille de
    fichier, processus, délai d'exécution, quota disque vérifié après chaque commande,
    environnement nettoyé (aucun secret transmis), arrêt de tout l'arbre de processus.
  - `DockerSandbox` : un conteneur jetable par commande, non-root, `--network none`,
    `--cap-drop ALL`, `no-new-privileges`, système de fichiers en lecture seule, limites
    CPU/mémoire/PIDs. Le socket Docker n'est jamais monté dans le conteneur.
- **Workspace** : écriture protégée (chemins `..`, absolus, liens symboliques refusés),
  versions numérotées et immuables (`project_versions` + ZIP), export ZIP sans `.venv` ni caches.
- **Pipeline** : planifier → générer → installer → tester → réparer → empaqueter → vérifier.
  - Génération : modèle déterministe (hors ligne), fichiers fournis, ou IA via la passerelle.
  - Réparation automatique par l'IA à partir de la vraie sortie des tests, **2 tentatives
    maximum**, interdiction de modifier les tests existants.
  - Un projet sans tests, ou dont les tests échouent, n'est **jamais** marqué réussi.
  - L'artefact n'est `verified` que si le ZIP se relit et contient tous les fichiers.
- **Orchestrateur** : Celery + Redis (accusé de réception tardif, redistribution si un worker
  tombe), annulation en moins d'une seconde, relance d'une tâche échouée.
- **Journaux réels** : chaque ligne stdout/stderr va dans `task_logs` ; flux en direct SSE.
- **API** : `/execution/start|status|logs|stop`, `/tasks`, `/tasks/{id}`,
  `/tasks/{id}/cancel|retry|stream`, `/projects/{id}/artifacts`, `/files/{id}`.
- Docker Compose : service `worker` ajouté.

## Démonstration réelle (exécutée dans cette session)

Serveur uvicorn + worker Celery réels, PostgreSQL et Redis réels, appels HTTP avec curl :
appareil invité → projet → `/execution/start` → la tâche passe par Celery → environnement
virtuel créé, pytest installé depuis PyPI, tests lancés dans la sandbox → ZIP vérifié téléchargé.

```
   fichier créé : README.md
   fichier créé : requirements.txt
   fichier créé : calc/__init__.py
   fichier créé : calc/core.py
   fichier créé : calc/__main__.py
   fichier créé : tests/test_core.py
   fichier créé : tests/__init__.py
   $ python3 -m venv .venv
   $ .venv/bin/python -m pip install -q -r requirements.txt
   $ .venv/bin/python -m pytest -q -p no:cacheprovider --color=no
   ...                                                                      [100%]
   3 passed in 0.01s
   Pipeline réussi : tests passés et artefact vérifié.
event: end
status: succeeded
  plan succeeded  
  generate succeeded  
  install succeeded  
  test succeeded {'errors': 0, 'failed': 0, 'passed': 3, 'skipped': 0} 
  package succeeded  1
  verify succeeded  
File Name                                             Modified             Size
README.md                                      2026-12-19 22:48:38          109
requirements.txt                               2026-12-19 22:48:38           14
calc/__init__.py                               2026-12-19 22:48:38           25
calc/__main__.py                               2026-12-19 22:48:38          313
calc/core.py                                   2026-12-19 22:48:38          361
tests/__init__.py                              2026-12-19 22:48:38            0
tests/test_core.py                             2026-12-19 22:48:38          526
```

## Vérifications

- `pytest -W error` : **62 réussis** (41 + 21 nouveaux), 0 échec, 0 avertissement.
  Les tests du pipeline exécutent vraiment venv, pip et pytest dans la sandbox.
- `ruff`, `alembic check` : OK. `docker compose config` : valide.

Nouveaux tests :

- `tests/test_execution.py::test_template_pipeline_really_runs_and_delivers_verified_zip` ✅
- `tests/test_execution.py::test_failing_tests_are_repaired_by_ai` ✅
- `tests/test_execution.py::test_without_ai_a_failure_is_reported_not_hidden` ✅
- `tests/test_execution.py::test_repair_attempts_are_bounded` ✅
- `tests/test_execution.py::test_repair_may_not_edit_tests` ✅
- `tests/test_execution.py::test_project_without_tests_is_not_marked_done` ✅
- `tests/test_execution.py::test_ai_generated_project` ✅
- `tests/test_execution.py::test_cancel_stops_a_running_task` ✅
- `tests/test_execution.py::test_task_stream_sse` ✅
- `tests/test_execution.py::test_validation_and_isolation` ✅
- `tests/test_sandbox.py::test_runs_command_and_captures_output` ✅
- `tests/test_sandbox.py::test_runs_as_unprivileged_user` ✅
- `tests/test_sandbox.py::test_network_is_cut_by_default` ✅
- `tests/test_sandbox.py::test_timeout_kills_process_tree` ✅
- `tests/test_sandbox.py::test_memory_limit` ✅
- `tests/test_sandbox.py::test_file_size_and_disk_limits` ✅
- `tests/test_sandbox.py::test_environment_is_scrubbed` ✅
- `tests/test_sandbox.py::test_cancel` ✅
- `tests/test_sandbox.py::test_docker_command_is_locked_down` ✅
- `tests/test_sandbox.py::test_workspace_rejects_path_traversal` ✅
- `tests/test_sandbox.py::test_workspace_zip_excludes_virtualenv` ✅

## Limites, dites honnêtement

- **Docker n'a pas pu être lancé ici** : `DockerSandbox` est testé sur la commande qu'il
  construit, pas en exécution réelle. Toute l'exécution réelle de cette phase passe par
  `LocalSandbox`.
- `LocalSandbox` isole le réseau, l'utilisateur et les ressources, mais pas la vue du système de
  fichiers : un projet peut lire les fichiers du système lisibles par tous (pas ceux de root
  ni les secrets de l'API). Pour le cloud multi-utilisateur, utiliser `DockerSandbox`.
- L'installation des dépendances a accès au réseau complet (pas seulement aux registres de
  paquets) ; les tests et l'exécution n'ont aucun réseau.
- La réparation par IA est testée avec un faux fournisseur : aucun vrai modèle n'a encore répondu.
- Piles prises en charge : Python et Node.js. Flutter (APK) et Windows (EXE) arrivent avec
  l'App Builder (phase 7) et le Worker Windows (phase 10).

## Phase 4 (suivante)

Application Android (Flutter) et mode invité : enregistrement de l'appareil, stockage local
SQLite, conversation en streaming, suivi des tâches en direct.
