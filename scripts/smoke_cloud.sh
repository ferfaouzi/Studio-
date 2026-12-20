#!/usr/bin/env bash
# Real checks against the deployed server, from the Internet. Prints a Markdown report.
#   scripts/smoke_cloud.sh https://ai-studio-2027.fly.dev
set -uo pipefail
URL=${1%/}
API="$URL/api/v1"
fail=0
ok() { echo "| $1 | ✅ | $2 |"; }
ko() { echo "| $1 | ❌ | $2 |"; fail=1; }
echo "| Vérification | Résultat | Détail |"
echo "|---|---|---|"
for i in $(seq 30); do
  H=$(curl -s --max-time 10 "$API/admin/health") && echo "$H" | grep -q '"status":"ok"' && break
  sleep 5
done
if echo "$H" | grep -q '"status":"ok"'; then ok "HTTPS + santé du serveur" "$(echo "$H" | head -c 300)"; else ko "Santé du serveur" "${H:-pas de réponse}"; fi
CERT=$(curl -svo /dev/null --max-time 10 "$URL/api/v1/admin/health" 2>&1 | grep -m1 -i "SSL certificate verify ok\|issuer:" | sed 's/^\* *//')
[ -n "$CERT" ] && ok "Certificat HTTPS" "$CERT" || ko "Certificat HTTPS" "non vérifié"
HTTP=$(curl -s -o /dev/null -w "%{http_code} -> %{redirect_url}" --max-time 10 "${URL/https:/http:}/api/v1/admin/health")
case "$HTTP" in 30[1278]*https://*) ok "HTTP redirigé vers HTTPS" "$HTTP" ;; *) ko "HTTP redirigé vers HTTPS" "$HTTP" ;; esac
INST=$(openssl rand -hex 16)
R=$(curl -s --max-time 15 -X POST "$API/devices/register" -H 'content-type: application/json' \
  -d "{\"installation_id\":\"$INST\",\"platform\":\"android\",\"locale\":\"fr\",\"app_version\":\"smoke\"}")
TOKEN=$(echo "$R" | python3 -c "import json,sys;print(json.load(sys.stdin).get('access_token',''))" 2>/dev/null)
[ -n "$TOKEN" ] && ok "Enregistrement invité" "jeton reçu" || ko "Enregistrement invité" "$R"
M=$(curl -s --max-time 15 "$API/models" -H "authorization: Bearer $TOKEN")
N=$(echo "$M" | python3 -c "import json,sys;print(len(json.load(sys.stdin)))" 2>/dev/null || echo 0)
[ "${N:-0}" -gt 0 ] && ok "Modèles IA disponibles" "$N : $(echo "$M" | python3 -c "import json,sys;print(', '.join(m['key'] for m in json.load(sys.stdin)))")" || ko "Modèles IA disponibles" "aucun (clé API manquante ou refusée ?)"
C=$(curl -s --max-time 120 -X POST "$API/assistant/chat" -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"message":"Réponds en une phrase : quelle est la capitale de la Tunisie ?","effort":"low"}')
REPLY=$(echo "$C" | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['reply']['content'][:200].replace('\n',' '), '— modèle', d['reply']['meta'].get('served_model'))" 2>/dev/null)
[ -n "$REPLY" ] && ok "Vraie réponse de l'IA" "$REPLY" || ko "Vraie réponse de l'IA" "$(echo "$C" | head -c 300)"
S=$(curl -s -N --max-time 120 -X POST "$API/assistant/stream" -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"message":"Compte de 1 à 5.","effort":"low"}' | grep -c '^event: delta')
[ "${S:-0}" -gt 0 ] && ok "Streaming (SSE)" "$S fragments reçus" || ko "Streaming (SSE)" "aucun fragment"
exit $fail
