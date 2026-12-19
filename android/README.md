# Application Android (Flutter)

Centre de contrôle mobile d'ALL-IN-ONE AI STUDIO 2027 (phase 4).

- Flutter 3.50.3 / Dart 3.14.3, Android 16 (API 36) en cible.
- Mode invité : identifiant d'installation local, enregistrement auprès du backend
  (`/api/v1/devices/register`), jeton gardé dans le Keystore Android.
- Hors ligne : conversations et brouillons dans SQLite, envoyés au retour du réseau.
- Langues : français, anglais, arabe (avec affichage de droite à gauche).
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

Par défaut l'application vise `http://10.0.2.2:8000` (le backend lancé sur la machine
hôte, vu depuis l'émulateur, en build debug). Le build release n'accepte que HTTPS :
saisir l'adresse HTTPS du backend dans Réglages.
