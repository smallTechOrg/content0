#!/usr/bin/env bash
# Deploy content0 to one Cloud Run stage. Used by .github/workflows/_deploy.yml and by a person.
#
#   STAGE=staging IMAGE=<registry>/app:<tag> deploy/deploy.sh            # deploy an image that is already pushed
#   STAGE=staging deploy/deploy.sh --build                               # build with Cloud Build first, then deploy
#   STAGE=staging deploy/deploy.sh --dry-run                             # print the commands, run nothing
#
# Everything else exists already, made by Terraform in smallTechOrg/infra (gcp/ai-agent-boilerplate0,
# product_content0.tf): the service account content0-<stage>-run, the database and user content0_<stage> on
# ai-agent-db, the bucket content0-<stage>-files, the queue content0-<stage>-jobs, the scheduler job
# content0-<stage>-tick, the secrets and their access, and public access to the service. This script only rolls the
# image and the settings and checks /health.
# Migrations run when the new revision starts (`content0 serve`, CONTENT0_AUTO_MIGRATE=true). No secret value
# passes through a deploy.
#
# Once per stage, after its first deploy, someone who may read the internal token (a project owner; GitHub's
# deployer may not) starts the every-minute tick, which Terraform creates paused:
#   STAGE=staging deploy/deploy.sh --tick
# The token goes straight from Secret Manager into the scheduler job's header and is never printed.
set -euo pipefail

: "${STAGE:?set STAGE=staging or STAGE=production}"
case "$STAGE" in staging|production) ;; *) echo "STAGE must be staging or production" >&2; exit 2 ;; esac
: "${PROJECT:=ai-agent-boilerplate0}"
: "${REGION:=us-central1}"
: "${DB_HOST:=10.110.112.7}"                                  # ai-agent-db private IP (Direct VPC egress)
: "${ZER0_ISSUER:=https://zer0.smalltech.in}"                  # staging signs in through the real Zer0 too
: "${ZER0_TENANTS:=smalltech}"
: "${LLM_BASE_URL:=https://api.router0.smalltech.in/v1}"
: "${LLM_MODEL:=claude-sonnet-5-5}"
: "${LLM_MODEL_FAST:=claude-haiku-5-5}"
: "${MAX_INSTANCES:=2}"

SERVICE="content0-${STAGE}"
SA="content0-${STAGE}-run@${PROJECT}.iam.gserviceaccount.com"
REPO="${REGION}-docker.pkg.dev/${PROJECT}/content0"
QUEUE="projects/${PROJECT}/locations/${REGION}/queues/content0-${STAGE}-jobs"
BUCKET="content0-${STAGE}-files"
TICK="content0-${STAGE}-tick"
VERSION="${VERSION:-$(git -C "$(dirname "$0")/.." rev-parse --short=7 HEAD)}"
if [ "$STAGE" = production ]; then
  PUBLIC_URL="${PUBLIC_URL:-https://content0.smalltech.in}"
  URL_FLAG="--no-default-url"                                 # only https://content0.smalltech.in (domain mapping)
else
  PUBLIC_URL="${PUBLIC_URL:-https://content0-staging-a23rjysfbq-uc.a.run.app}"
  URL_FLAG="--default-url"
fi

BUILD=0
DRY=0
START_TICK=0
for arg in "$@"; do
  case "$arg" in
    --build) BUILD=1 ;;
    --dry-run) DRY=1 ;;
    --tick) START_TICK=1 ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

run() {  # print the command, run it unless --dry-run
  printf '$'; printf ' %q' "$@"; printf '\n'
  if [ "$DRY" -eq 0 ]; then "$@"; fi
}
gc() { run gcloud --project "$PROJECT" --quiet "$@"; }

if [ "$START_TICK" -eq 1 ]; then
  echo "==> scheduler ${TICK}: POST ${PUBLIC_URL}/internal/tick every minute with the internal token"
  if [ "$DRY" -eq 1 ]; then
    echo "\$ gcloud scheduler jobs update http ${TICK} --location ${REGION} --uri ${PUBLIC_URL}/internal/tick --update-headers \"Authorization=Bearer \$(gcloud secrets versions access latest --secret content0-${STAGE}-internal-token)\""
  else
    # Read first: a failed read must stop here, not leave the job with an empty bearer.
    token="$(gcloud --project "$PROJECT" secrets versions access latest --secret "content0-${STAGE}-internal-token")"
    [ -n "$token" ] || { echo "content0-${STAGE}-internal-token is empty" >&2; exit 1; }
    gcloud --project "$PROJECT" --quiet scheduler jobs update http "$TICK" --location "$REGION" \
      --uri "${PUBLIC_URL}/internal/tick" --http-method POST --update-headers "Authorization=Bearer ${token}" >/dev/null
    unset token
  fi
  gc scheduler jobs resume "$TICK" --location "$REGION"
  exit 0
fi

if [ "$BUILD" -eq 1 ]; then
  IMAGE="${REPO}/app:${VERSION}-manual-$(date +%m%d%H%M)"
  echo "==> build ${IMAGE} with Cloud Build"
  gc builds submit --region "$REGION" --tag "$IMAGE" "$(dirname "$0")/.."
fi
: "${IMAGE:?set IMAGE=<registry>/app:<tag> or pass --build}"

# Plain settings ("|" separates them: values may hold commas). --update-env-vars and --update-secrets change only
# these keys: settings Terraform put on the service stay (--set-* would replace the whole list).
ENV_VARS="^|^CONTENT0_ENV=${STAGE}"
ENV_VARS+="|CONTENT0_PUBLIC_URL=${PUBLIC_URL}|CONTENT0_VERSION=${VERSION}|CONTENT0_HOST=0.0.0.0"
ENV_VARS+="|CONTENT0_COOKIE_SECURE=true|CONTENT0_BROWSER_CHANNEL=chromium|CONTENT0_LOG_FORMAT=json"
ENV_VARS+="|CONTENT0_AUTO_MIGRATE=true|CONTENT0_DB_POOL_SIZE=3|CONTENT0_DB_MAX_OVERFLOW=2"
ENV_VARS+="|CONTENT0_JOB_MODE=cloud_tasks|CONTENT0_CLOUD_TASKS_QUEUE=${QUEUE}"
ENV_VARS+="|CONTENT0_FILES_BACKEND=gcs|CONTENT0_FILES_BUCKET=${BUCKET}"
ENV_VARS+="|CONTENT0_ZER0_ISSUER=${ZER0_ISSUER}|CONTENT0_ZER0_CLIENT_ID=content0|CONTENT0_ZER0_TENANTS=${ZER0_TENANTS}"
ENV_VARS+="|CONTENT0_LLM_BASE_URL=${LLM_BASE_URL}|CONTENT0_LLM_MODEL=${LLM_MODEL}|CONTENT0_LLM_MODEL_FAST=${LLM_MODEL_FAST}"

# Secrets from Secret Manager (Cloud Run reads them as the runtime service account).
SECRETS="CONTENT0_DATABASE_URL=content0-${STAGE}-db-url:latest"
SECRETS+=",CONTENT0_SECRET_KEY=content0-${STAGE}-secret-key:latest"
SECRETS+=",CONTENT0_INTERNAL_TOKEN=content0-${STAGE}-internal-token:latest"
SECRETS+=",CONTENT0_LLM_API_KEY=content0-${STAGE}-router0-api-key:latest"
SECRETS+=",CONTENT0_ZER0_CLIENT_SECRET=content0-zer0-client-secret:latest"
if [ "$STAGE" = production ]; then
  SECRETS+=",CONTENT0_MCP_TOKEN=content0-mcp-token:latest"   # Zer0 calls only the registry's /mcp (production)
fi
# Zernio (posting and reading LinkedIn pages, X, Instagram): optional. Mounted only once content0-<stage>-zernio-api-key
# has a value, since Cloud Run refuses a revision whose secret has no version. Without it, a tenant pastes its own key
# on Connections. A dry run assumes it is set.
ZERNIO_SECRET="content0-${STAGE}-zernio-api-key"
if [ "$DRY" -eq 1 ] || [ -n "$(gcloud --project "$PROJECT" secrets versions list "$ZERNIO_SECRET" \
    --filter=state:ENABLED --limit=1 --format='value(name)' 2>/dev/null)" ]; then
  SECRETS+=",CONTENT0_ZERNIO_API_KEY=${ZERNIO_SECRET}:latest"
else
  echo "==> ${ZERNIO_SECRET} has no value: CONTENT0_ZERNIO_API_KEY not mounted (paste the key on Connections)"
fi

echo "==> deploy ${SERVICE} (${IMAGE}, version ${VERSION})"
# Public access is Terraform's (no --allow-unauthenticated here). One request runs one job: a 60-minute
# request timeout covers the 30-minute task deadline; Chromium and ffmpeg want 2 CPUs and 4 GiB.
gc run deploy "$SERVICE" --region "$REGION" --image "$IMAGE" --service-account "$SA" "$URL_FLAG" \
  --port 8080 --cpu 2 --memory 4Gi --concurrency 8 --timeout 3600 --cpu-boost \
  --min-instances 0 --max-instances "$MAX_INSTANCES" \
  --network default --subnet default --vpc-egress private-ranges-only \
  --update-env-vars "$ENV_VARS" --update-secrets "$SECRETS"

echo "==> health: ${PUBLIC_URL}/health reports version ${VERSION}"
if [ "$DRY" -eq 0 ]; then
  for attempt in 1 2 3 4 5 6 7 8 9 10; do
    body="$(curl -fsS -m 30 "${PUBLIC_URL}/health" || true)"
    echo "$body"
    if printf %s "$body" | grep -Eq "\"status\": *\"ok\"" && printf %s "$body" | grep -Eq "\"version\": *\"${VERSION}\""; then
      echo "content0 ${STAGE} is serving ${VERSION}: ${PUBLIC_URL}"
      exit 0
    fi
    echo "not serving ${VERSION} yet (attempt ${attempt})"; sleep 15
  done
  echo "health check failed" >&2
  exit 1
fi
