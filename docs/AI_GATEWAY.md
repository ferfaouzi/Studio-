# AI Gateway — guide de configuration

La passerelle donne accès à plusieurs fournisseurs d'IA derrière une seule API. Les clés
restent sur le serveur, chiffrées en base ; elles ne sont jamais renvoyées par l'API ni
incluses dans les applications.

## Adaptateurs disponibles

| Adaptateur | Couvre | Notes |
|---|---|---|
| `anthropic` | Claude (Opus 5.5, Sonnet 5.5, Haiku 5.5, Fable…) | SDK officiel `anthropic` ; streaming ; repli serveur en cas de refus activé par défaut sur les modèles qui le permettent (`config.refusal_fallbacks=false` pour le couper) |
| `openai_compat` | OpenAI, **Ollama**, **LM Studio**, **llama.cpp server**, vLLM, Mistral, Groq, OpenRouter… | protocole Chat Completions ; `base_url` obligatoire, clé facultative pour un serveur local |

## Mise en route

1. Enregistrer un appareil (`POST /api/v1/devices/register`) et noter `user_id`.
2. Donner les droits d'administration à cet utilisateur :
   `cd backend && uv run python -m app.cli make-admin <user_id>`
3. Ajouter un fournisseur :

```bash
# Claude
curl -X POST $API/api/v1/providers -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"slug":"anthropic","display_name":"Anthropic","adapter":"anthropic","api_key":"sk-ant-...","priority":10}'

# Ollama local
curl -X POST $API/api/v1/providers -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"slug":"ollama","display_name":"Ollama","adapter":"openai_compat","base_url":"http://localhost:11434/v1","is_local":true,"priority":50}'
```

4. Découvrir les modèles : `POST /api/v1/providers/{id}/discover`
5. (Facultatif) prix et modèle de repli :
   `PATCH /api/v1/providers/models/{model_id}` avec `input_cost_per_mtok`, `output_cost_per_mtok`
   (Claude Opus 5.5 : 4 et 20 USD), `fallback_model_id`.

## Comportement du routeur

- **Sans modèle choisi** : on essaie les modèles par priorité du fournisseur.
- **Modèle choisi** : ce modèle, puis seulement sa chaîne `fallback_model_id`.
- **Nouvelles tentatives** : erreurs passagères (délai, 429, 5xx) réessayées avec attente
  exponentielle (`STUDIO_GATEWAY_MAX_ATTEMPTS`, défaut 2), puis modèle suivant.
- **Clé invalide ou modèle introuvable** : modèle suivant, sans nouvelle tentative.
- **Requête invalide ou refus** : erreur renvoyée telle quelle (un autre modèle échouerait pareil).
- **Streaming** : le repli n'a lieu qu'avant le premier mot ; ensuite une erreur est signalée
  (`event: error`, `partial: true`) et le texte partiel est conservé, marqué `interrupted`.
- **Coupe-circuit** : après 3 échecs consécutifs, un fournisseur est ignoré pendant 60 s.
- **Usage et coût** : chaque appel écrit une ligne `usage_logs` (jetons, coût, latence).

## Limites

- `STUDIO_RATE_LIMIT_PER_MINUTE` (30) par utilisateur sur l'assistant.
- Invités : `STUDIO_GUEST_DAILY_CLOUD_REQUESTS` (50) appels cloud par jour ; au-delà, seuls
  les modèles locaux sont utilisés s'il y en a, sinon 503.

## Streaming (SSE)

`POST /api/v1/assistant/stream` renvoie :

```
event: meta   data: {"conversation_id": "...", "user_message_id": "..."}
event: delta  data: {"text": "Bon"}
event: delta  data: {"text": "jour"}
event: done   data: {"message_id": "...", "model": "...", "provider": "...", "input_tokens": 12, "output_tokens": 3}
```
