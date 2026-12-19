# Architecture — ALL-IN-ONE AI STUDIO 2027

Statut : phase 1 (socle). Ce document décrit l'architecture cible et indique, pour chaque bloc,
la phase où il devient réel. Rien n'est présenté comme fonctionnel avant d'être testé.

## 1. Vue d'ensemble

```mermaid
flowchart LR
  subgraph Clients
    A[Android<br/>Flutter<br/>centre de contrôle]
    W[Windows<br/>Flutter Desktop]
    B[Web<br/>Next.js + TS]
  end
  subgraph Cloud["Backend cloud (monolithe modulaire, FastAPI)"]
    API[API REST /api/v1<br/>+ SSE]
    GW[AI Gateway]
    EE[Moteur d'exécution<br/>autonome]
    Q[(Redis<br/>file + cache)]
    PG[(PostgreSQL)]
    S3[(Stockage objet<br/>local / S3)]
    SB[Sandbox Docker<br/>non-root, limité]
  end
  LW[Worker Windows local<br/>optionnel]
  P1[Fournisseurs IA cloud]
  P2[Modèles locaux<br/>llama.cpp / Ollama]

  A & W & B -->|HTTPS + JWT appareil| API
  API --> GW & EE
  API --> PG
  EE --> Q --> SB
  EE --> S3
  GW --> P1
  GW --> P2
  W <-->|tâches locales| LW
  LW -->|heartbeat, logs| API
```

Les clés des fournisseurs IA ne quittent jamais le backend : les clients reçoivent un jeton
d'appareil, jamais une clé d'API.

## 2. Modules du monolithe et frontières

Chaque module est un paquet Python dans `backend/app/` avec ses modèles, services et routes.
Un module n'importe que les *services* d'un autre, jamais ses tables directement, ce qui permet
de l'extraire plus tard en microservice.

| Module | Rôle | Phase |
|---|---|---|
| `identity` | utilisateurs, invités, appareils, abonnements | 1 ✅ |
| `projects` | projets, versions, fichiers | 1 (modèle + CRUD) ✅, 6 |
| `ai_gateway` | adaptateurs fournisseurs, routage, repli, coût, santé | 2 ✅ |
| `assistant` | conversations, messages, mémoire, streaming | 2 (chat + SSE) ✅, 5 |
| `execution` | planificateur, orchestrateur, sandbox, tests, réparation | 3 ✅ |
| `builder` | génération et compilation d'apps | 7 |
| `studios` | document, image, musique, vidéo, ingénierie, recherche | 8–9 |
| `agents` | agents spécialisés, permissions, limites | 9 |
| `sync` | synchronisation hors ligne | 4 |
| `audit` | journal de sécurité, usage | 1 ✅ |

## 3. Moteur d'exécution autonome (phase 3 ✅)

Les 18 composants demandés se regroupent en 6 services réels :

```mermaid
flowchart TB
  R[Requête en langage naturel] --> PL
  subgraph Plan
    PL[Project Planner] --> AS[Architecture Selector]
  end
  AS --> OR[Task Orchestrator]
  subgraph Workspace
    FS[File System Manager]
    DM[Dependency Manager]
    EM[Environment Manager]
    DB[Database Manager]
    VM[Project Version Manager]
  end
  subgraph Run["Exécution (sandbox)"]
    SBM[Docker Sandbox Manager]
    TE[Terminal Execution Manager]
    RM[Resource Management]
  end
  subgraph Quality
    TA[Test Automation]
    ED[Error Detection]
    AR[Automatic Repair<br/>tentatives limitées]
  end
  subgraph Deliver
    BC[Build & Compilation]
    AE[Artifact Export]
  end
  MON[Execution Monitoring<br/>logs réels → task_logs → SSE]

  OR --> CG[Code Generation] --> FS
  OR --> Workspace --> Run --> Quality
  ED --> AR --> FS
  Quality -->|tests verts| Deliver
  Run -.-> MON
  Quality -.-> MON
  Deliver -.-> MON
```

Règle stricte : une tâche n'est `succeeded` que si ses vérifications (tests, présence et
validité de l'artefact) ont réellement réussi. Chaque ligne affichée dans le tableau de bord
provient d'une ligne de `task_logs` écrite par le processus qui l'a produite.

## 4. Flux d'une demande

```mermaid
sequenceDiagram
  participant U as Utilisateur (Android)
  participant API
  participant EE as Orchestrateur
  participant GW as AI Gateway
  participant SB as Sandbox
  U->>API: POST /builder/create {instruction}
  API->>EE: tâche "plan" (queued)
  EE->>GW: analyse + plan
  GW-->>EE: plan structuré
  EE->>SB: créer workspace, générer, installer
  SB-->>EE: stdout/stderr réels
  EE->>SB: exécuter tests
  alt échec
    EE->>GW: logs d'erreur → correctif minimal
    EE->>SB: ré-exécuter les tests concernés
  end
  EE->>API: artefact vérifié + rapport
  API-->>U: SSE: statut, logs, liens de téléchargement
```

## 5. Trois environnements d'exécution

| Environnement | Fait | Ne fait pas |
|---|---|---|
| Cloud (sandbox Docker) | IA, builds distants, tests, APK via image SDK Android | accès aux fichiers de l'utilisateur |
| Worker Windows | fichiers locaux, EXE, APK si SDK présent, tests locaux | rien sans approbation pour les actions sensibles |
| Android | contrôle, suivi, approbations, aperçu, téléchargements, IA locale légère | compilation lourde (non supportée par l'OS) |

La table `execution_environments` enregistre chaque environnement, ses capacités et son dernier
battement de cœur. L'orchestrateur n'envoie une tâche qu'à un environnement qui déclare la
capacité requise.

## 6. Données

21 entités, identifiants UUID, clés étrangères toutes indexées, contraintes CHECK sur les
statuts, migrations Alembic identiques pour PostgreSQL (serveur) et SQLite (stockage local).

```mermaid
erDiagram
  users ||--o{ devices : possède
  users ||--o{ subscriptions : a
  users ||--o{ projects : possède
  projects ||--o{ project_versions : versionne
  projects ||--o{ files : contient
  projects ||--o{ tasks : exécute
  projects ||--o{ build_artifacts : produit
  users ||--o{ conversations : mène
  conversations ||--o{ messages : contient
  users ||--o{ agents : crée
  agents ||--o{ agent_permissions : limite
  users ||--o{ memories : contrôle
  tasks ||--o{ task_logs : journalise
  tasks }o--|| execution_environments : "s'exécute sur"
  ai_providers ||--o{ ai_models : expose
  ai_models ||--o{ provider_capabilities : "vérifie"
  devices ||--o{ synchronization_jobs : synchronise
  users ||--o{ usage_logs : consomme
  users ||--o{ audit_logs : trace
  build_artifacts }o--|| files : "pointe vers"
```

Données sensibles : `ai_providers.api_key` est chiffrée au repos (Fernet) ; les secrets
d'appareil sont stockés hachés (SHA-256) ; un invité est une vraie ligne `users`
(`is_guest = true`) pour qu'un compte futur puisse reprendre ses données.

## 7. Sécurité

- Jeton d'appareil JWT signé côté serveur ; le secret d'appareil est rendu une seule fois et
  vit dans le Keystore Android / DPAPI Windows.
- Isolation par propriétaire : toute route filtre par `owner_id` ; un objet d'un autre
  utilisateur renvoie 404, pour ne pas révéler qu'il existe.
- Suppression : confirmation explicite obligatoire (`confirm=true`, sinon 428).
- Sandbox (phase 3) : conteneurs non-root, `--cap-drop=ALL`, `no-new-privileges`, limites
  CPU/RAM/disque/PIDs, délai d'expiration, réseau coupé par défaut, workspace temporaire
  détruit après usage, jamais de socket Docker monté.
- Production : l'API refuse de démarrer avec les clés de développement.
