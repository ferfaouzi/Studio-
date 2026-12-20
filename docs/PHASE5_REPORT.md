# Rapport — Phase 5 : assistant central, conversations, et correction du mode hors ligne

Date : 20/12/2026 · Backend 0.5.0 · App Android 0.5.0 (versionCode 2)

## 1. Correction du mode hors ligne (signalée sur téléphone réel)

**Cause.** L'APK 0.4.0 visait `http://10.0.2.2:8000`. Cette adresse n'existe que dans
l'émulateur Android (elle y désigne le PC hôte). Sur un vrai téléphone elle ne mène nulle part,
et le build release refusait en plus tout HTTP. L'app restait donc « Hors ligne » sans dire pourquoi.

**Corrigé :**
- Détection de la connexion en trois étapes réelles : réseau du téléphone (connectivity_plus),
  appel `GET /api/v1/admin/health` du serveur (base de données et Redis vérifiées côté serveur),
  puis jeton de l'appareil invité. « En ligne » n'est affiché qu'après les trois.
- Raison exacte affichée : aucun serveur configuré, pas de réseau, serveur injoignable,
  certificat HTTPS invalide, serveur qui n'est pas un backend AI Studio, serveur en panne,
  appareil non enregistré, ou mode hors ligne choisi.
- Bouton En ligne / Hors ligne (en haut à droite) : ouvre le panneau de connexion avec l'état,
  l'heure de la dernière vérification, le temps de réponse, la version de l'API, l'adresse du
  serveur, « Tester maintenant » et l'interrupteur « Travailler hors ligne ».
- Reconnexion automatique : nouvel essai après 3 s, 6 s, 12 s, 24 s, 48 s puis chaque minute ;
  immédiatement quand le réseau du téléphone change ; contrôle toutes les 20 s une fois connecté.
- Une erreur réseau pendant l'utilisation relance tout de suite la vérification.
- Jeton refusé (serveur réinitialisé) : nouvel enregistrement invité automatique.
- Messages écrits hors ligne, ou dont l'envoi échoue faute de réseau : gardés en brouillon,
  compteur visible, envoyés automatiquement au retour de la connexion.
- Aucun appel ne bloque l'interface : délais de 6 s (vérification) et 30 s (requêtes).
- Adresse du serveur : `192.168.1.10:8000` devient `http://192.168.1.10:8000` ; un nom public
  devient `https://…`. HTTP n'est accepté que vers le réseau local (10.x, 192.168.x,
  172.16–31.x, 100.64–127.x, localhost, *.local) ; toute adresse publique exige HTTPS.

**Ce qu'il faut pour être « En ligne » sur le téléphone :** un backend joignable. Il n'y a pas
encore de serveur hébergé (prévu en phase 12). Aujourd'hui : lancer le backend sur un PC du même
Wi-Fi (`uvicorn app.main:app --host 0.0.0.0 --port 8000`) et saisir l'adresse du PC dans l'app.

## 2. Assistant central (phase 5)

Backend :
- `POST /files/upload` : images PNG/JPEG/GIF/WebP, PDF, texte UTF-8, 20 Mo max. Le type vient
  des octets, pas de l'extension. PDF corrompus ou chiffrés refusés. Pas d'antivirus dans cet
  environnement : les fichiers sont marqués `not_scanned` et ne sont jamais exécutés.
- Pièces jointes dans `/assistant/chat` et `/assistant/stream` : images envoyées aux modèles
  capables de vision (sinon erreur claire « no available model supports: vision ») ; PDF en
  natif pour Claude, en texte extrait (pypdf) pour les modèles compatibles OpenAI/locaux.
- `POST /assistant/conversations/{id}/regenerate` et `POST /assistant/messages/{id}/edit` (SSE) :
  l'ancienne version est conservée (`is_active=false`, migration `1ecc74a260bc`), consultable
  avec `?include_inactive=true`, et n'est plus envoyée au modèle.
- `GET /assistant/conversations/{id}/export?format=md|json`, `GET /assistant/search?q=`
  (caractères `%` et `_` échappés, uniquement vos messages), `PATCH` pour renommer, archiver,
  rattacher à un projet.
- Mémoire contrôlée par l'utilisateur : `/memories` (liste, ajout, désactivation, suppression),
  portée globale ou par projet, injectée dans le prompt système seulement si activée.
- Contexte : budget de tokens estimé (150 000 par défaut), les tours les plus anciens sont
  retirés et le nombre est indiqué (`context_dropped`).
- Langue : détection arabe, tunisien (écriture arabe et « arabizi » 3/7/9), français, anglais ;
  le modèle reçoit la consigne de répondre dans la langue détectée.

App Android : historique avec recherche, renommer, exporter (copie Markdown), archiver,
supprimer avec confirmation ; appui long sur un message : copier, modifier, régénérer,
mémoriser ; pièces jointes ; écran Mémoire ; interface en tunisien (تونسي, droite à gauche).

## 3. Vérifications réelles

- Backend : 82 tests pytest passent (20 nouveaux), ruff propre, migration vérifiée.
- App : `flutter analyze` sans problème ; 23 tests passent (connexion, phase 5, existants).
- **Test réel app ↔ backend** (`android/test/live_backend_test.dart`) : le vrai client HTTP de
  l'app contre le vrai backend (uvicorn + PostgreSQL + Redis), sans faux serveur :
  enregistrement invité, jeton, message stocké, puis arrêt du serveur → état « serveur
  injoignable » en moins de 8 s, message gardé en brouillon → redémarrage → reconnexion et
  brouillon bien arrivé sur le serveur (retrouvé par la recherche). Passé dans cette session ;
  ajouté à la CI (job `live`).
- APK release 0.5.0 construit : 53,8 Mo, SHA-256 `efbd473f5ca9aba7ea9fbbed518e26954202392a86ac9d52f6585438b62a5fd8`, aucune clé trouvée dedans.

## Limites

- Pas encore testé sur votre téléphone par moi : seul votre essai le confirmera.
- Aucun modèle IA n'est configuré sur un serveur réel : sans clé API ou modèle local, le
  backend garde vos messages mais répond « aucun modèle disponible ».
- APK signé avec la clé de test (debug).
