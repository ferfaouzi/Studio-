# Rapport — Phase 4 : application Android et mode invité

Date : 19/12/2026 · Version de l'app : 0.4.0 (versionCode 1)

## Livré

- **App Flutter** (`android/`) : thème sombre émeraude, menu des 14 sections du cahier des
  charges ; les studios pas encore construits sont visibles mais désactivés
  (« Bientôt · phase N »), rien n'est simulé.
- **Mode invité** : identifiant d'installation généré localement, enregistrement et
  renouvellement du jeton auprès du backend, jeton gardé dans le Keystore Android.
- **Assistant** : réponses en flux (SSE `/assistant/chat/stream`), bouton Stop, choix du modèle
  parmi ceux que le backend déclare disponibles.
- **Hors ligne** : l'état « en ligne » n'est affiché qu'après un vrai appel `/admin/health`
  réussi. Sans réseau, les messages deviennent des brouillons SQLite, envoyés au retour.
- **Projets et tâches** : liste et création de projets, lancement du pipeline de la phase 3,
  tableau de bord d'une tâche en direct (étapes, journaux, annulation, relance, artefacts).
- **Langues** : français, anglais, arabe avec affichage de droite à gauche.
- **Sécurité** : aucune clé de fournisseur IA dans l'app ; build release limité à HTTPS
  (`usesCleartextTraffic=false`), HTTP autorisé seulement en debug pour l'émulateur.
- **CI** : `.github/workflows/android.yml` (analyse, tests, build APK release, artefact).

## Vérifications réelles

- `flutter analyze` : aucun problème.
- `flutter test` : 8/8 tests passent (backend simulé au niveau HTTP, SQLite réel sur fichier).
- `flutter build apk --release` : réussi dans cette session.
  - `app-release.apk`, 53,1 Mo, SHA-256
    `e9a9ef62506ba4c8e28f3c632b9683e2f296cfa33aeeeebe7a5552a3ca7af993`.
  - `aapt2 dump badging` : paquet `com.allinonestudio.ai_studio`, version 0.4.0, libellé
    « AI Studio », permissions INTERNET et ACCESS_NETWORK_STATE seulement, ABIs arm64-v8a,
    armeabi-v7a, x86_64.
  - Recherche de clés (`sk-ant-`, `sk-…`, `AKIA…`) dans l'APK décompressé : aucune trouvée.
- Backend : inchangé, 62 tests.

## Limites, dites honnêtement

- L'APK n'a pas été lancé sur un téléphone ou un émulateur ici (pas d'accélération KVM).
  Les écrans sont vérifiés par les tests de widgets, pas sur un appareil réel.
- L'APK est signé avec la clé **debug** : installable pour essai, pas publiable sur un store.
- Il n'existe pas encore de backend hébergé en HTTPS. Sans lui, l'app fonctionne en mode
  hors ligne (brouillons) ; pour la connecter, saisir l'adresse HTTPS du backend dans Réglages.
- Aucun modèle IA réel n'a encore répondu (pas de clé fournie), comme en phase 2.
- Environnement de build : Maven Central répondait HTTP 429 aux clients Java de cette machine ;
  le build est passé par un petit proxy de cache local basé sur curl. Ce contournement n'est
  pas dans le dépôt et la CI GitHub n'en a pas besoin.

## Prochaine phase

Phase 5 : application web Next.js.
