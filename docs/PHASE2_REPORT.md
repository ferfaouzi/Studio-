# Rapport — Phase 2 : socle backend et AI Gateway

Date : 19/12/2026 · Version : 0.2.0

## Livré

- **AI Gateway** indépendante des fournisseurs (`backend/app/ai_gateway/`) :
  - adaptateur `anthropic` (SDK officiel 2.23, streaming, repli serveur en cas de refus) ;
  - adaptateur `openai_compat` (OpenAI, Ollama, LM Studio, llama.cpp, vLLM, Mistral, Groq…) ;
  - découverte des modèles et de leurs capacités déclarées ;
  - routage par priorité, nouvelles tentatives avec attente exponentielle, chaîne de repli,
    coupe-circuit, santé des fournisseurs, estimation du coût, journal d'usage.
- **Administration des fournisseurs** : `/providers` (CRUD, découverte, santé, prix et repli
  par modèle). Clés chiffrées, jamais renvoyées, actions tracées dans `audit_logs`.
- **Catalogue** `/models` : seuls les modèles actifs et les capacités vérifiées.
- **Première conversation** : `/assistant/chat`, `/assistant/stream` (SSE),
  `/assistant/conversations` (liste, recherche, détail, suppression). Historique envoyé au
  modèle, saisie de l'utilisateur sauvegardée avant l'appel IA, réponse partielle conservée.
- **Limites** : débit par minute et quota cloud quotidien des invités (Redis), avec repli
  automatique vers un modèle local quand le quota est atteint.
- `/admin/metrics` et une commande `python -m app.cli make-admin`.
- Guide : [AI_GATEWAY.md](AI_GATEWAY.md)

## Vérifications réellement exécutées

- `pytest -W error` : **41 réussis** (16 de la phase 1 + 25 nouveaux), 0 échec, 0 avertissement
- `ruff check`, `ruff format --check`, `alembic check` : OK (pas de changement de schéma)

Nouveaux tests :

- `tests/test_assistant.py::test_provider_admin_is_protected_and_hides_keys` ✅
- `tests/test_assistant.py::test_models_list_shows_only_verified_capabilities` ✅
- `tests/test_assistant.py::test_health_check_reports_invalid_credentials` ✅
- `tests/test_assistant.py::test_first_real_conversation_round_trip` ✅
- `tests/test_assistant.py::test_stream_sse_events_and_persistence` ✅
- `tests/test_assistant.py::test_provider_failure_keeps_user_input` ✅
- `tests/test_assistant.py::test_stream_error_event` ✅
- `tests/test_assistant.py::test_no_provider_returns_503` ✅
- `tests/test_assistant.py::test_rate_limit` ✅
- `tests/test_assistant.py::test_guest_cloud_quota_falls_back_to_local` ✅
- `tests/test_assistant.py::test_admin_metrics` ✅
- `tests/test_gateway.py::test_anthropic_adapter_streams_through_official_sdk` ✅
- `tests/test_gateway.py::test_anthropic_refusal_and_auth_errors_are_mapped` ✅
- `tests/test_gateway.py::test_anthropic_model_discovery_reads_declared_capabilities` ✅
- `tests/test_gateway.py::test_openai_compat_chat_stream_and_errors` ✅
- `tests/test_gateway.py::test_cost_estimation` ✅
- `tests/test_gateway.py::test_router_falls_back_to_next_provider_after_retries` ✅
- `tests/test_gateway.py::test_router_retries_transient_error_on_same_provider` ✅
- `tests/test_gateway.py::test_explicit_model_uses_its_fallback_chain_only` ✅
- `tests/test_gateway.py::test_bad_request_is_not_retried_elsewhere` ✅
- `tests/test_gateway.py::test_circuit_breaker_skips_failing_provider` ✅
- `tests/test_gateway.py::test_no_provider_configured_fails_clearly` ✅
- `tests/test_gateway.py::test_local_only_mode_excludes_cloud` ✅
- `tests/test_gateway.py::test_stream_falls_back_only_before_first_token` ✅
- `tests/test_gateway.py::test_usage_is_logged_with_cost` ✅

## Comment les fournisseurs sont testés, honnêtement

Les tests utilisent des **faux serveurs au niveau HTTP** qui reproduisent le format réel des
API Anthropic et OpenAI (SSE compris). Le vrai SDK Anthropic, les vrais adaptateurs et le vrai
code d'analyse tournent ; seul l'aller-retour réseau est simulé. **Aucun vrai modèle n'a répondu
dans cette phase** : il n'y a pas de clé d'API dans cet environnement, et les sites de modèles
locaux (Hugging Face, Ollama) y sont bloqués. `api.anthropic.com` est joignable : avec une clé,
la passerelle fonctionnera sans changement de code.

## Phase 3 (suivante)

Moteur d'exécution autonome et sandbox : planificateur, orchestrateur de tâches (Celery +
Redis), workspace de projet, exécution isolée (conteneurs non-root, limites CPU/RAM/disque,
réseau coupé), journaux réels en direct, tests automatiques et réparation limitée.
