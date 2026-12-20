# Application Android (Flutter)

Centre de contrôle mobile d'ALL-IN-ONE AI STUDIO 2027 (phase 4).

- Flutter 3.50.3 / Dart 3.14.3, Android 16 (API 36) en cible.
- Mode invité : identifiant d'installation local, enregistrement auprès du backend
  (`/api/v1/devices/register`), jeton gardé dans le Keystore Android.
- Hors ligne : conversations et brouillons dans SQLite, envoyés au retour du réseau.
- Langues : français, anglais, arabe et tunisien (affichage de droite à gauche).
- Aucune clé de fournisseur IA dans l'application : tout passe par le backend.

## Commandes

```bash
flutter pub get
flutter analyze
flutter test
flutter build apk --release
```

L'APK est dans `build/app/outputs/flutter-apk/app-release.apk`. La CI
(`.github/workflows/android.yml`) le construit aussi et le publie comme artefact.

## Serveur

Touchez le bouton En ligne / Hors ligne (en haut à droite) ou Réglages, saisissez l'adresse
du backend, puis « Tester maintenant ».

- Backend sur un PC du même Wi-Fi : sur le PC, `uvicorn app.main:app --host 0.0.0.0 --port 8000`,
  puis dans l'app `192.168.x.x:8000` (l'adresse IP du PC). HTTP est accepté vers le réseau local.
- Backend sur Internet : `https://…` obligatoire.
- Émulateur (build debug) : `http://10.0.2.2:8000` est utilisé par défaut.

## Test réel avec le backend

```bash
STUDIO_DATABASE_URL=... STUDIO_REDIS_URL=... ../scripts/live_backend.sh /tmp/live_ctl 8765 &
STUDIO_LIVE_URL=http://127.0.0.1:8765 STUDIO_LIVE_CONTROL=/tmp/live_ctl \
  flutter test test/live_backend_test.dart
```
