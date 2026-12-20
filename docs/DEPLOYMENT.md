# Déploiement du backend dans le Cloud (Fly.io)

But : l'app Android fonctionne seule, en 4G ou en Wi-Fi, sans PC ni configuration.

## Architecture

```
Téléphone (APK) ──HTTPS──▶ https://ai-studio-2027-tn.fly.dev  (Fly.io, Paris)
                             └─ une micro-VM toujours allumée
                                ├─ API FastAPI + moteur d'exécution (sandbox)
                                ├─ SQLite sur un disque persistant de 1 Go (/data)
                                └─ secrets : clé Claude, clé JWT, clé de chiffrement
                                     │
                                     └──HTTPS──▶ API Claude (Anthropic)
```

- HTTPS et certificat : automatiques (Fly.io, domaine `*.fly.dev`).
- Base de données : SQLite sur volume (sauvegardes quotidiennes du volume par Fly.io).
  Pour grandir : passer `STUDIO_DATABASE_URL` à PostgreSQL et `STUDIO_REDIS_URL` à Redis,
  sans changer le code (les deux modes sont testés).
- Secrets : uniquement côté serveur (`fly secrets`). Rien dans l'APK, rien dans le dépôt.
- Le modèle IA est configuré tout seul au démarrage à partir de la clé Claude ; modèles activés :
  Claude Opus 5.5 (par défaut), puis Sonnet 5.5 et Haiku 5.5 en secours.
- Protection du budget : 50 requêtes IA par jour et par appareil invité, 1 000 par jour pour tout
  le serveur, 30 nouveaux appareils par heure et par réseau.

## Ce que vous devez faire (une seule fois, environ 10 minutes)

1. **Compte Fly.io** : créez un compte sur https://fly.io. Fly.io peut demander une carte
   bancaire. L'offre gratuite donne 5 $ d'utilisation par mois ; ce serveur (1 machine
   partagée 512 Mo + 1 Go de disque) coûte environ 4 à 5 $ par mois, couvert par cette offre
   d'après la page de prix de décembre 2026.
2. **Jeton Fly.io** : dans le tableau de bord Fly.io, menu *Tokens*, créez un jeton
   d'organisation (ou `fly tokens create org`). Copiez-le.
3. **Clé API Claude** : sur https://console.anthropic.com, *API keys*, créez une clé et ajoutez
   du crédit. Fixez une limite de dépense mensuelle dans *Limits* : c'est votre garde-fou.
4. **Secrets GitHub** : dépôt `ferfaouzi/Studio-` > *Settings* > *Secrets and variables* >
   *Actions* > *New repository secret* :
   - `FLY_API_TOKEN` = le jeton Fly.io
   - `ANTHROPIC_API_KEY` = la clé Claude
5. **Lancer** : onglet *Actions* > *deploy* > *Run workflow*.

Ne collez jamais ces clés dans une conversation ou un fichier : seulement dans les secrets GitHub.

## Ce que fait le workflow `deploy` (automatique)

1. Crée l'application Fly.io et son disque au premier lancement.
2. Génère les secrets du serveur (JWT, chiffrement) une seule fois, sans les afficher.
3. Construit et déploie l'image (`backend/Dockerfile.cloud`, `backend/fly.toml`).
4. Teste le serveur depuis Internet (`scripts/smoke_cloud.sh`) : HTTPS, certificat, redirection
   HTTP→HTTPS, enregistrement invité, modèles, vraie réponse de Claude, streaming.
5. Lance le test réel de l'app (`android/test/live_backend_test.dart`) contre le serveur Cloud.
6. Construit l'APK avec l'adresse du serveur intégrée et le publie dans une *Release* GitHub,
   avec `server.json` (l'app s'en sert pour retrouver le serveur s'il change d'adresse).

Chaque `push` sur `main` qui touche le backend ou l'app refait tout cela.

## Si le nom `ai-studio-2027-tn` est déjà pris

Ajoutez une variable de dépôt (*Settings > Secrets and variables > Actions > Variables*)
`FLY_APP` avec un autre nom, puis relancez le workflow.
