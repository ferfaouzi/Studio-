# Audit et feuille de route : « Usine logicielle IA autonome »

Date : 20/12/2026 · Version de l'application auditée : 0.6.0 (commit 3ab5321)

Ce document répond à la demande : « tu écris l'idée d'un programme, AI Studio fait le
maximum tout seul et te donne un vrai APK ou EXE, pas seulement du code ». Il dit ce qui
existe, ce qui est possible sur un Galaxy A15, ce qui ne l'est pas, et dans quel ordre on
le construit. Rien ici n'est présenté comme fait s'il n'a pas été vérifié.

## 1. Ce qui existe déjà (vérifié par des tests)

| Module | État | Preuve |
|---|---|---|
| Backend FastAPI (auth invité, projets, passerelle IA, quotas) | Fonctionne | 88 tests pytest, CI verte |
| Moteur d'exécution (bac à sable Linux, versions, réparation IA bornée) | Fonctionne sur un serveur Linux | Phase 3, 62 tests au moment de la phase |
| App Android Flutter (assistant, pièces jointes, mémoire, FR/EN/AR/tunisien) | Fonctionne | 26 tests + 2 tests réels contre un backend |
| Connexion en ligne / hors ligne réelle, brouillons envoyés au retour | Fonctionne | Tests live : arrêt et redémarrage du serveur |
| Déploiement cloud Fly.io + APK de release | Prêt, **jamais déployé** | Il manque les secrets GitHub `FLY_API_TOKEN` et `ANTHROPIC_API_KEY` |
| IA réelle | **Aucune IA n'a encore répondu** | Pas de clé API ; Hugging Face bloqué dans l'environnement de développement |

Conclusion de l'audit : la base (app, backend, exécution, réseau) est saine, mais
l'application dépend aujourd'hui d'un serveur et d'une clé API. La nouvelle demande exige
l'inverse : hors ligne, sans clé, sans compte.

## 2. Ce que le téléphone peut faire, et ce qu'il ne peut pas faire

Matériel cible : Samsung Galaxy A15, 8 Go de RAM, MediaTek Helio G99
(2 cœurs rapides + 6 cœurs économes), sans GPU utilisable par llama.cpp.

| Tâche | Sur le téléphone ? | Explication |
|---|---|---|
| Faire tourner un modèle de code GGUF (llama.cpp) | **Oui** | Qwen2.5-Coder 3B Q4_K_M (~2 Go) tient en RAM. Vitesse attendue : quelques mots par seconde, à mesurer sur l'appareil. |
| Rédiger le cahier des charges, l'architecture, le code | **Oui** (modèle local) | La qualité d'un modèle 3B est nettement inférieure à un modèle cloud : projets simples à moyens. |
| Éditeur, explorateur de fichiers, diff, annuler, sauvegardes | **Oui** | C'est du Flutter pur. |
| Exécuter et tester du Python | **Partiel** | Possible en embarquant un interpréteur Python pour Android (Chaquopy ou équivalent). À évaluer : taille de l'APK et sécurité. |
| Compiler un APK Android (Gradle, SDK Android, JDK) | **Non** | Gradle et le SDK Android ne tournent pas sur Android ; il faut 3 à 6 Go d'outils et un JDK. |
| Compiler un EXE Windows | **Non** | Il faut une machine Windows (ou un runner Windows). |
| Signer un APK pour l'installer | **Non** sur le téléphone, **oui** dans le build distant | La clé de signature reste dans les secrets GitHub, jamais dans l'app. |

**Décision prise par Faouzi le 20/12/2026 :** les vrais APK et EXE sont construits par
**GitHub Actions** (gratuit pour un dépôt public, runners Linux et Windows). L'app envoie
le projet généré dans un dépôt, déclenche le build, suit les journaux, renvoie les erreurs
au modèle pour correction, puis télécharge l'APK/EXE produit et vérifie sa présence et son
empreinte SHA-256 avant de le proposer.

Conséquence honnête : la génération (idée → code) peut être 100 % hors ligne ; la
**compilation** d'un APK ou d'un EXE a besoin d'Internet le temps du build.

## 3. Architecture cible

```
Idée (texte, FR/EN/AR/tunisien)
  │
  ▼
Moteur IA local (llama.cpp, un seul gros modèle chargé à la fois)
  │  agents = rôles et prompts différents sur le même modèle :
  │  architecte → Android / Windows / Web / base de données → QA → sécurité → débogueur
  ▼
Projet sur le téléphone (fichiers + versions + sauvegarde avant chaque modification)
  │
  ├── Python / Web : test local (si interpréteur embarqué) ─┐
  │                                                         │ erreurs → débogueur (boucle bornée)
  └── Android / Windows : GitHub Actions ───────────────────┘
          │
          ▼
     APK / EXE vérifiés (existence, taille, SHA-256) → installation / partage
```

Les « 8 agents » ne sont pas 8 modèles : un téléphone 8 Go ne peut en charger qu'un seul.
Ce sont 8 rôles successifs du même modèle, avec un état partagé (le projet).

## 4. Feuille de route

| Étape | Contenu | Statut |
|---|---|---|
| 1 | Moteur IA local : détection RAM/stockage/cœurs, catalogue de modèles, choix automatique, téléchargement avec reprise et vérification SHA-256, chargement à la demande, chat hors ligne en flux, arrêt, mise en pause quand l'app passe en arrière-plan | **Fait (0.7.0)**, voir §5 |
| 2 | Projets locaux : arborescence de fichiers, éditeur, versions, diff, annuler, sauvegarde automatique avant modification | À faire |
| 3 | Pipeline d'agents : cahier des charges → stack → architecture → fichiers, étapes affichées en direct (Analyse → Conception → Programmation → Compilation → Tests → Correction → Livraison), annulation et reprise | À faire |
| 4 | Builds distants GitHub Actions : modèles de projets Flutter/Kotlin/Python, workflow de build, lecture des journaux, boucle de correction, téléchargement et vérification de l'APK/EXE | À faire (nécessite un jeton GitHub fourni par Faouzi, stocké dans le Keystore) |
| 5 | Exécution Python locale et tests (évaluation d'un interpréteur embarqué) | À évaluer |
| 6 | Version Windows de l'app (Flutter Desktop) avec le même moteur local (modèle 7B possible sur PC) | Phase 10 |

## 5. Étape 1 : ce qui a été réellement vérifié

- llama.cpp via `llamadart` 0.33.0 (FFI) tourne réellement : test natif sous Linux avec
  un petit modèle GGUF **à poids aléatoires** créé par `scripts/make_test_gguf.py`. Il
  prouve que le pipeline est réel (chargement, génération en flux, arrêt), pas la qualité
  des réponses.
- Téléchargement : reprise après coupure (en-tête Range), reprise quand le serveur ignore
  Range, pause, délai d'inactivité de 45 s, fichier **supprimé** si le SHA-256 ne
  correspond pas, jamais chargé sans vérification.
- Le SHA-256 attendu vient de l'API Hugging Face (`lfs.oid`), il n'est pas inventé.
- Chargement refusé si la RAM libre est insuffisante (au lieu d'un plantage).
- Un seul modèle chargé : charger un modèle décharge le précédent.
- Historique tronqué pour tenir dans le contexte du modèle.

**Pas encore vérifié :** le téléchargement réel depuis Hugging Face (bloqué dans
l'environnement de développement), la vitesse et la température sur un vrai Galaxy A15.
Ce sera la première chose à tester sur le téléphone avec l'APK 0.7.0.
