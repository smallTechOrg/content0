#!/usr/bin/env bash
# One-time go-live of a content0 stage, run by a project owner after smallTechOrg/infra created its resources:
#
#   gcloud auth login && deploy/setup.sh staging
#
# It asks for nothing to paste: every value is generated here and goes straight into Secret Manager, never on screen.
# 1. fills the empty secrets and creates the database user, 2. tells GitHub where to deploy, 3. asks before each
# deploy (Zer0, so that sign-in knows content0; then content0) and waits for it, 4. starts the every-minute tick.
# Safe to run again: a secret that has a value is left alone.
# Optional later: content0-<stage>-router0-api-key (making posts) and content0-<stage>-zernio-api-key (else paste the
# Zernio key on Connections); the next deploy picks them up.
set -euo pipefail

STAGE="${1:?staging or production}"
case "$STAGE" in staging|production) ;; *) echo "staging or production" >&2; exit 2 ;; esac
PROJECT=ai-agent-boilerplate0
REGION=us-central1
INSTANCE=ai-agent-db
DB_HOST=10.110.112.7
REPO=smallTechOrg/content0
cd "$(dirname "$0")/.."

g() { gcloud --project "$PROJECT" --quiet "$@"; }
ready() { [ -n "$(g secrets versions list "$1" --filter=state:ENABLED --limit=1 --format='value(name)')" ]; }
put() { printf %s "$2" | g secrets versions add "$1" --data-file=- >/dev/null; echo "  filled  $1"; }
random() { openssl rand -base64 48 | tr -d '\n=+/' | cut -c1-48; }
fill() { if ready "$1"; then echo "  kept    $1"; else put "$1" "$(random)"; fi; }
pair() {  # two secrets that hold the same value
  local value
  if ready "$1" && ready "$2"; then echo "  kept    $1, $2"; return; fi
  if ready "$1"; then value="$(g secrets versions access latest --secret "$1")"; put "$2" "$value"
  elif ready "$2"; then value="$(g secrets versions access latest --secret "$2")"; put "$1" "$value"
  else value="$(random)"; put "$1" "$value"; put "$2" "$value"; fi
}
yes_to() { local answer; read -r -p "$1 [y/N] " answer; [ "$answer" = y ] || [ "$answer" = Y ]; }
deploy_and_wait() {  # repo, workflow file
  local before id=""
  before="$(gh run list --repo "$1" --workflow "$2" --limit 1 --json databaseId --jq '.[0].databaseId // 0')"
  gh workflow run "$2" --repo "$1" --ref main
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    sleep 3
    id="$(gh run list --repo "$1" --workflow "$2" --limit 1 --json databaseId --jq '.[0].databaseId // 0')"
    [ "$id" != "$before" ] && break
  done
  [ "$id" != "$before" ] || { echo "the deploy of $1 did not start" >&2; exit 1; }
  gh run watch "$id" --repo "$1" --exit-status --interval 20 >/dev/null || {
    echo "the deploy failed: gh run view $id --repo $1 --log-failed" >&2; exit 1; }
  echo "  deployed $1"
}

g secrets describe "content0-$STAGE-db-url" >/dev/null || { echo "Sign in first: gcloud auth login" >&2; exit 1; }
gh auth status >/dev/null || { echo "Sign in first: gh auth login" >&2; exit 1; }

echo "==> 1. secrets and the database user ($STAGE)"
pair content0-zer0-client-secret zer0-oidc-secret-content0
# Zer0 calls content0's tools only in production; filling these earlier would make Zer0 call an address that is not there.
if [ "$STAGE" = production ]; then pair content0-mcp-token zer0-mcp-token-content0; fi
fill "content0-$STAGE-secret-key"
fill "content0-$STAGE-internal-token"
if ready "content0-$STAGE-db-url"; then echo "  kept    content0-$STAGE-db-url"; else
  password="$(random)-Aa1"
  if g sql users list --instance "$INSTANCE" --format='value(name)' | grep -qx "content0_$STAGE"; then verb=set-password; else verb=create; fi
  g sql users "$verb" "content0_$STAGE" --instance "$INSTANCE" --password "$password" >/dev/null
  put "content0-$STAGE-db-url" "postgresql+psycopg://content0_$STAGE:$password@$DB_HOST:5432/content0_$STAGE"
  unset password
fi

echo "==> 2. where GitHub deploys to"
gh variable set GCP_PROJECT --repo "$REPO" --body "$PROJECT"
gh variable set GCP_REGION --repo "$REPO" --body "$REGION"
gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --repo "$REPO" \
  --body projects/870371939888/locations/global/workloadIdentityPools/github/providers/content0-github
gh variable set GCP_DEPLOYER_SA --repo "$REPO" --body "zer0-deployer@$PROJECT.iam.gserviceaccount.com"

echo "==> 3. deploys"
if yes_to "Deploy the live Zer0 now, so that it knows content0 (about 4 minutes)?"; then
  deploy_and_wait smallTechOrg/zer0 deploy.yml
fi
if ! yes_to "Deploy content0 $STAGE now (about 15 minutes)?"; then
  echo "Later: run this again. The tick is not started."; exit 0
fi
deploy_and_wait "$REPO" "deploy-$STAGE.yml"

echo "==> 4. the every-minute tick"
STAGE="$STAGE" deploy/deploy.sh --tick
echo "Done. Give people a role on content0 in Zer0 (https://zer0.smalltech.in), then open content0 $STAGE."
