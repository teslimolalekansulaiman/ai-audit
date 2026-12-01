#!/usr/bin/env bash
#
# Deploy one environment.
#
#   deploy/deploy.sh dev        # from staging
#   deploy/deploy.sh stable     # from main, and it asks first
#
# There are two deployments and one of them is the one your team is looking at,
# so this exists to make the difference between them impossible to get wrong by
# typing. It resolves every value itself - no exported variables, which do not
# survive a Cloud Shell reconnect and which, passed empty, override a build
# config's defaults rather than falling back to them.
#
# Flags:
#   --branch X   deploy this branch instead of the environment's own
#   --member M   who may reach it (default: whoever may reach stable today)
#   --no-iap     skip the sign-in setup, leaving Cloud Run IAM alone
#   --yes        do not ask, for a stable deploy
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${HERE}/.." && pwd)"

ENVIRONMENT="${1:-}"
if [ -z "${ENVIRONMENT}" ]; then
  echo "Usage: deploy/deploy.sh uat [--branch X] [--member domain:example.com]" >&2
  echo "                             [--no-iap] [--yes]" >&2
  exit 2
fi
shift

OVERRIDE_BRANCH=""
MEMBER=""
WANT_IAP=true
ASSUME_YES=false
while [ $# -gt 0 ]; do
  case "$1" in
    --branch) OVERRIDE_BRANCH="${2:-}"; shift 2 ;;
    --member) MEMBER="${2:-}"; shift 2 ;;
    --no-iap) WANT_IAP=false; shift ;;
    --yes|-y) ASSUME_YES=true; shift ;;
    *) echo "Unknown flag: $1" >&2; exit 2 ;;
  esac
done

# shellcheck source=environments.sh
. "${HERE}/environments.sh"

WANT_BRANCH="${OVERRIDE_BRANCH:-${BRANCH}}"
ON_BRANCH="$(git -C "${ROOT}" rev-parse --abbrev-ref HEAD)"
# A CI checkout is detached, so the branch has to come from the runner. Without
# this the automatic deploy refuses itself: it compares 'HEAD' with 'dev' and
# concludes it is on the wrong branch.
if [ "${ON_BRANCH}" = "HEAD" ]; then
  ON_BRANCH="${GITHUB_REF_NAME:-HEAD}"
fi
SHA="$(git -C "${ROOT}" rev-parse --short HEAD)"

# The image is tagged with the commit, so an uncommitted edit deploys under a
# tag that does not describe it - and the rollback to that tag will not
# reproduce it. Worth stopping for on stable; worth saying on dev.
DIRTY=""
if [ -n "$(git -C "${ROOT}" status --porcelain)" ]; then
  DIRTY="yes"
fi

if [ "${ON_BRANCH}" != "${WANT_BRANCH}" ]; then
  echo "Refusing: ${ENVIRONMENT} deploys from '${WANT_BRANCH}', and you are on '${ON_BRANCH}'."
  echo
  echo "  git checkout ${WANT_BRANCH} && git pull"
  echo
  echo "Or deploy this branch deliberately:  deploy/deploy.sh ${ENVIRONMENT} --branch ${ON_BRANCH}"
  exit 1
fi

# Behind the remote means deploying something that is not what the branch says.
git -C "${ROOT}" fetch -q origin "${WANT_BRANCH}" 2>/dev/null || true
BEHIND="$(git -C "${ROOT}" rev-list --count "HEAD..origin/${WANT_BRANCH}" 2>/dev/null || echo 0)"

SQL_INSTANCE="$(gcloud sql instances describe "${SQL_INSTANCE_NAME}" \
  --format='value(connectionName)' 2>/dev/null || true)"
if [ -z "${SQL_INSTANCE}" ]; then
  echo "Cannot find the Cloud SQL instance '${SQL_INSTANCE_NAME}'." >&2
  echo "If it is stopped, start it:  gcloud sql instances patch ${SQL_INSTANCE_NAME} --activation-policy=ALWAYS" >&2
  exit 1
fi

if ! gcloud secrets describe "${DB_SECRET}" >/dev/null 2>&1; then
  echo "The secret '${DB_SECRET}' does not exist, so this environment has no database yet."
  echo "Create it once:  deploy/new-environment.sh ${ENVIRONMENT}"
  exit 1
fi

# Checked here rather than discovered by the deploy. A named secret that does
# not exist fails inside `gcloud run services replace`, several minutes in,
# with a message about the revision - and the fix is a command nobody has to
# hand at that point.
if [ -n "${LLM_SECRET}" ] && ! gcloud secrets describe "${LLM_SECRET}" >/dev/null 2>&1; then
  echo "The secret '${LLM_SECRET}' does not exist, and ${ENVIRONMENT} sends"
  echo "generation to ${LLM_BASE_URL}, which needs it."
  echo
  echo "Create it. Typed at a prompt and piped, so the key is never an"
  echo "argument - it stays out of the shell history and the process list:"
  echo
  echo "  read -rs -p 'key: ' K; echo"
  echo "  printf '%s' \"\$K\" | gcloud secrets create ${LLM_SECRET} --data-file=-"
  echo "  unset K"
  exit 1
fi

# Who may reach it is given, not inferred. It used to be copied from whichever
# service was already deployed, so that a company's domain was not a line of
# code and a new environment could not open wider than the old one. In a
# project that holds only this deployment there is nothing to copy from: the
# lookup found no service, returned nothing, and the deploy granted access to
# nobody - leaving a URL that answers 403 to everyone, for a reason printed
# several hundred lines earlier.
#
# So it is --member or nothing, and nothing says so plainly below.

# A service that does not exist yet has no IAP annotation to preserve, so the
# first deploy of an environment has to turn it on rather than carry it
# forward - otherwise the new URL answers 403 to everyone, including you.
FIRST_DEPLOY=false
if ! gcloud run services describe "${SERVICE}" --region "${REGION}" >/dev/null 2>&1; then
  FIRST_DEPLOY=true
fi
IAP_SETTING=preserve
if [ "${WANT_IAP}" = "true" ] && [ "${FIRST_DEPLOY}" = "true" ]; then
  IAP_SETTING=true
fi

WHERE="on the sidecar"
[ -n "${LLM_BASE_URL}" ] && WHERE="at ${LLM_BASE_URL}"
EMB_WHERE="on the sidecar"
[ -n "${EMBEDDING_BASE_URL}" ] && EMB_WHERE="at ${EMBEDDING_BASE_URL}"
SIDECAR_NOTE=""
if [ -z "${LLM_BASE_URL}" ] || [ -z "${EMBEDDING_BASE_URL}" ]; then
  SIDECAR_NOTE=" for the app, plus the sidecar"
fi

cat <<SUMMARY

  environment   ${ENVIRONMENT}
  branch        ${WANT_BRANCH} @ ${SHA}$([ -n "${DIRTY}" ] && echo "  (UNCOMMITTED CHANGES)")
  service       ${SERVICE}$([ "${FIRST_DEPLOY}" = "true" ] && echo "  (new)")
  database      ${DB_NAME} on ${SQL_INSTANCE_NAME}
  secret        ${DB_SECRET}
  region        ${REGION}
  runs as       ${RUN_SA:-default compute account}
  generation    ${GENERATION_MODEL} ${WHERE}
  embeddings    ${EMBEDDING_MODEL} ${EMB_WHERE}
  instance      ${APP_CPU} CPU / ${APP_MEMORY}${SIDECAR_NOTE}
  reachable by  ${MEMBER:-no one. Pass --member domain:example.com (or
                group:team@example.com) to grant access during this deploy,
                or reach it afterwards with: gcloud run services proxy
                ${SERVICE} --region ${REGION}}
  sign-in       $([ "${WANT_IAP}" = "true" ] && echo "IAP (${IAP_SETTING})" || echo "not touched")

SUMMARY

if [ "${BEHIND}" != "0" ]; then
  echo "  origin/${WANT_BRANCH} is ${BEHIND} commit(s) ahead of you. Pull first, or you are"
  echo "  deploying an older commit than the branch name suggests."
  echo
fi

if [ "${ENVIRONMENT}" = "stable" ] && [ "${ASSUME_YES}" != "true" ]; then
  # Nothing is reading a terminal in CI, so a prompt there is not a question -
  # it is a hang, or an EOF read as a wrong answer. Refuse instead, and say so.
  if [ ! -t 0 ]; then
    echo "Refusing: stable is deployed by a person, after someone has looked."
    echo "Nothing here can answer the confirmation, so this would either hang"
    echo "or proceed on an empty reply. Run deploy/deploy.sh stable by hand."
    exit 1
  fi
  echo "This is the deployment your team has the link to."
  read -r -p "Type the environment name to continue: " CONFIRM
  if [ "${CONFIRM}" != "stable" ]; then
    echo "Nothing was deployed."
    exit 1
  fi
fi

RUN_SA_SUB="${RUN_SA}"
# Pipe-delimited, and not comma-delimited, because one of these values is
# itself a comma-separated list. gcloud reads --substitutions as a dictionary
# whose pairs are separated by commas, so a capability list of
# "json_output,document_understanding,temperature" is read as three entries and
# the second one - having no "=" in it - is rejected:
#
#   argument --substitutions: Bad syntax for dict arg: [document_understanding]
#
# The ^DELIM^ prefix is gcloud's own escape for exactly this: it names the
# separator for the rest of the argument. A pipe, because nothing passed here
# can contain one - these are model names, URLs, integers and capability
# names, and a URL's "://" is not a delimiter under any of them.
gcloud builds submit "${ROOT}" --config "${HERE}/cloudbuild.sidecar.yaml" \
  --substitutions="^|^SHORT_SHA=${SHA}|_REGION=${REGION}|_REPO=${REPO}\
|_SERVICE=${SERVICE}|_MIGRATE_JOB=${MIGRATE_JOB}|_SQL_INSTANCE=${SQL_INSTANCE}\
|_DB_SECRET=${DB_SECRET}|_RUN_SA=${RUN_SA_SUB}|_NETWORK=${NETWORK}|_SUBNET=${SUBNET}\
|_MAX_INSTANCES=${MAX_INSTANCES}|_INVOKER=${MEMBER}|_IAP=${IAP_SETTING}\
|_LLM_TARGET=${LLM_TARGET}|_LLM_BASE_URL=${LLM_BASE_URL}|_LLM_SECRET=${LLM_SECRET}\
|_MODELS=${SIDECAR_MODELS}\
|_LOCAL_MODELS=${LOCAL_MODELS}|_LOCAL_GENERATION_MODEL=${LOCAL_GENERATION_MODEL}\
|_LOCAL_CAPABILITIES=${LOCAL_CAPABILITIES}|_LOCAL_PROFILE_NAME=${LOCAL_PROFILE_NAME}\
|_LOCAL_EMBEDDING_MODEL=${LOCAL_EMBEDDING_MODEL}\
|_LOCAL_EMBEDDING_BATCH_SIZE=${LOCAL_EMBEDDING_BATCH_SIZE}\
|_LOCAL_EMBEDDING_CONCURRENCY=${LOCAL_EMBEDDING_CONCURRENCY}\
|_LOCAL_MAX_CONCURRENCY=${LOCAL_MAX_CONCURRENCY}\
|_HOSTED_PROFILE_NAME=${HOSTED_PROFILE_NAME}\
|_REMOTE_PROFILE_NAME=${REMOTE_PROFILE_NAME}|_REMOTE_BASE_URL=${REMOTE_BASE_URL}\
|_REMOTE_SECRET=${REMOTE_SECRET}|_REMOTE_GENERATION_MODEL=${REMOTE_GENERATION_MODEL}\
|_REMOTE_CAPABILITIES=${REMOTE_CAPABILITIES}\
|_REMOTE_MAX_OUTPUT_TOKENS=${REMOTE_MAX_OUTPUT_TOKENS}\
|_REMOTE_MAX_CONCURRENCY=${REMOTE_MAX_CONCURRENCY}\
|_GENERATION_MODEL=${GENERATION_MODEL}|_MAX_OUTPUT_TOKENS=${MAX_OUTPUT_TOKENS}\
|_CAPABILITIES=${CAPABILITIES}|_REASONING_EFFORT=${REASONING_EFFORT}\
|_REASONING_MODEL=${REASONING_MODEL}|_READING_MODEL=${READING_MODEL}\
|_RAG_MODEL=${RAG_MODEL}|_REPORT_MODEL=${REPORT_MODEL}|_DRAFTING_MODEL=${DRAFTING_MODEL}\
|_CLASSIFY_MODEL=${CLASSIFY_MODEL}|_CHAT_MODEL=${CHAT_MODEL}\
|_HYPOTHESIS_MODEL=${HYPOTHESIS_MODEL}|_CHALLENGE_MODEL=${CHALLENGE_MODEL}\
|_TRANSLATE_MODEL=${TRANSLATE_MODEL}\
|_EMBEDDING_BASE_URL=${EMBEDDING_BASE_URL}|_EMBEDDING_SECRET=${EMBEDDING_SECRET}\
|_EMBEDDING_MODEL=${EMBEDDING_MODEL}\
|_EMBEDDING_DIMENSIONS=${EMBEDDING_DIMENSIONS}\
|_EMBEDDING_BATCH_SIZE=${EMBEDDING_BATCH_SIZE}\
|_EMBEDDING_CONCURRENCY=${EMBEDDING_CONCURRENCY}\
|_APP_CPU=${APP_CPU}|_APP_MEMORY=${APP_MEMORY}"

# Only on creation. On every later deploy the annotation is carried through by
# the build itself, and re-running this would be two more minutes for nothing.
if [ "${WANT_IAP}" = "true" ] && [ "${FIRST_DEPLOY}" = "true" ] && [ -n "${MEMBER}" ]; then
  echo
  echo "--- new service: setting up the sign-in allow-list ---"
  gcloud builds submit "${ROOT}" --config "${HERE}/cloudbuild.iap.yaml" \
    --substitutions=_REGION="${REGION}",_SERVICE="${SERVICE}",_MEMBER="${MEMBER}"
fi

echo
echo "--- ${ENVIRONMENT} is at ---"
gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)'
