#!/usr/bin/env bash
#
# Deploy an environment automatically, whenever its branch is pushed.
#
#   deploy/auto-deploy.sh dev          # every push to staging deploys dev
#   deploy/auto-deploy.sh dev --off    # stop
#   deploy/auto-deploy.sh dev --status
#
# A Cloud Build trigger running the same build the manual script runs, so an
# automatic deploy and a hand-run one cannot drift apart. The values a trigger
# needs are frozen into it when it is created, so re-run this after changing
# anything in environments.sh.
#
# One thing a trigger cannot do is ask. deploy.sh stops and makes you type the
# environment name before touching the deployment your team is looking at; a
# trigger fires on the push. That is the right trade for dev, where the point
# is to see a branch without ceremony, and a decision worth making deliberately
# for stable - so this refuses stable unless you say --i-mean-it.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${HERE}/.." && pwd)"

ENVIRONMENT="${1:-}"
if [ -z "${ENVIRONMENT}" ]; then
  echo "Usage: deploy/auto-deploy.sh <stable|dev> [--off] [--status]" >&2
  exit 2
fi
shift

ACTION=on
FORCE_STABLE=false
while [ $# -gt 0 ]; do
  case "$1" in
    --off) ACTION=off; shift ;;
    --status) ACTION=status; shift ;;
    --i-mean-it) FORCE_STABLE=true; shift ;;
    *) echo "Unknown flag: $1" >&2; exit 2 ;;
  esac
done

# shellcheck source=environments.sh
. "${HERE}/environments.sh"

TRIGGER="eaudit-${ENVIRONMENT}-on-push"

if [ "${ACTION}" = "status" ]; then
  gcloud builds triggers describe "${TRIGGER}" --region="${TRIGGER_REGION_HINT:-global}" \
    --format='yaml(name, github.push.branch, disabled, substitutions)' 2>/dev/null \
    || echo "No trigger named ${TRIGGER}. Nothing deploys ${ENVIRONMENT} automatically."
  exit 0
fi

if [ "${ACTION}" = "off" ]; then
  removed=false
  for r in global "${REGION}" us-central1 europe-west1; do
    gcloud builds triggers delete "${TRIGGER}" --region="$r" --quiet 2>/dev/null \
      && { echo "Removed ${TRIGGER} (${r})."; removed=true; }
  done
  [ "${removed}" = "true" ] \
    && echo "Pushes to ${BRANCH} no longer deploy anything." \
    || echo "No trigger named ${TRIGGER} to remove."
  exit 0
fi

if [ "${ENVIRONMENT}" = "stable" ] && [ "${FORCE_STABLE}" != "true" ]; then
  echo "Refusing to auto-deploy stable."
  echo
  echo "Every push to ${BRANCH} would go straight to the deployment your team"
  echo "has the link to, with nothing between the push and the people using it."
  echo "That is a reasonable thing to want once ${BRANCH} is protected and only"
  echo "reached through review. Say so explicitly:"
  echo
  echo "  deploy/auto-deploy.sh stable --i-mean-it"
  exit 1
fi

# From the remote, so a fork or a rename does not need editing here.
ORIGIN="$(git -C "${ROOT}" remote get-url origin)"
REPO_PATH="${ORIGIN#*github.com[:/]}"
REPO_PATH="${REPO_PATH%.git}"
REPO_OWNER="${REPO_PATH%%/*}"
REPO_NAME="${REPO_PATH##*/}"
if [ -z "${REPO_OWNER}" ] || [ "${REPO_OWNER}" = "${REPO_PATH}" ]; then
  echo "Could not read a GitHub owner/repo out of '${ORIGIN}'." >&2
  exit 1
fi

SQL_INSTANCE="$(gcloud sql instances describe "${SQL_INSTANCE_NAME}" \
  --format='value(connectionName)')"

# Cloud Build links a GitHub repository in one of two ways, and they are not
# interchangeable:
#
#   1st generation  the Cloud Build GitHub App. Triggers name the repository as
#                   --repo-owner/--repo-name and live in the 'global' region.
#   2nd generation  a host connection and a repository resource under it.
#                   Triggers name it as --repository=<full resource path> and
#                   must live in the same region as the connection.
#
# The console creates the second kind now, so a script that only speaks the
# first fails with "Request contains an invalid argument" both before the
# repository is connected and after - which reads as the connection not having
# worked. So look for a 2nd-generation link first, and fall back.
CONNECTION_REGION="${CONNECTION_REGION:-${REGION}}"
REPOSITORY=""
for candidate_region in "${CONNECTION_REGION}" us-central1 europe-west1; do
  [ -n "${REPOSITORY}" ] && break
  for connection in $(gcloud builds connections list --region="${candidate_region}" \
      --format='value(name)' 2>/dev/null); do
    match="$(gcloud builds repositories list \
      --region="${candidate_region}" --connection="${connection##*/}" \
      --format='value(name, remoteUri)' 2>/dev/null \
      | grep -i "[:/]${REPO_OWNER}/${REPO_NAME}\(\.git\)\?$" | head -1 | cut -f1)"
    if [ -n "${match}" ]; then
      REPOSITORY="${match}"
      TRIGGER_REGION="${candidate_region}"
      break
    fi
  done
done
TRIGGER_REGION="${TRIGGER_REGION:-global}"

if ! gcloud secrets describe "${DB_SECRET}" >/dev/null 2>&1; then
  echo "The secret '${DB_SECRET}' does not exist yet." >&2
  echo "Run deploy/new-environment.sh ${ENVIRONMENT} first, and deploy once by hand." >&2
  exit 1
fi

# A trigger's own substitutions are frozen at creation, so replacing it is how
# it is updated. Nothing is lost: the history belongs to the builds, not to it.
for r in global "${REGION}" us-central1 europe-west1; do
  gcloud builds triggers delete "${TRIGGER}" --region="$r" --quiet 2>/dev/null || true
done

if [ -n "${REPOSITORY}" ]; then
  echo "Creating ${TRIGGER} in ${TRIGGER_REGION} against the connected repository:"
  echo "  ${REPOSITORY}"
  REPO_FLAGS=(--repository="${REPOSITORY}")
else
  echo "Creating ${TRIGGER} in ${TRIGGER_REGION} against ${REPO_OWNER}/${REPO_NAME}"
  echo "  (no 2nd-generation connection found; trying the GitHub App)"
  REPO_FLAGS=(--repo-owner="${REPO_OWNER}" --repo-name="${REPO_NAME}")
fi
echo "  push to ${BRANCH} -> deploy ${ENVIRONMENT}"
echo

# SHORT_SHA is not passed here. A trigger-fired build takes it from the commit
# that fired it, which is the whole reason it exists - and passing one would
# pin every automatic deploy to whatever was checked out the day this ran.
if ! gcloud builds triggers create github \
     --name="${TRIGGER}" \
     --region="${TRIGGER_REGION}" \
     "${REPO_FLAGS[@]}" \
     --branch-pattern="^${BRANCH}\$" \
     --build-config=deploy/cloudbuild.sidecar.yaml \
     --description="Deploy ${ENVIRONMENT} on every push to ${BRANCH}" \
     --substitutions=_REGION="${REGION}",_REPO="${REPO}",_SERVICE="${SERVICE}",\
_MIGRATE_JOB="${MIGRATE_JOB}",_SQL_INSTANCE="${SQL_INSTANCE}",_DB_SECRET="${DB_SECRET}",\
_RUN_SA="${RUN_SA}",_NETWORK="${NETWORK}",_SUBNET="${SUBNET}",\
_MAX_INSTANCES="${MAX_INSTANCES}",_IAP=preserve; then
  {
    echo
    echo "The trigger was not created."
    if [ -z "${REPOSITORY}" ]; then
      cat <<'HELP'
No connected repository was found, so this fell back to the Cloud Build GitHub
App and that is not linked either. "Request contains an invalid argument" is
what both look like.

Connect it once, in the console - it needs someone who can authorise the
install on GitHub's side:

  https://console.cloud.google.com/cloud-build/repositories

Use "2nd gen", connect the GitHub host, then link this repository. Then run
this script again: it finds the connection itself.
HELP
      echo "Searched for a connection in: ${CONNECTION_REGION}, us-central1, europe-west1."
      echo "If you connected it somewhere else:  CONNECTION_REGION=<region> deploy/auto-deploy.sh ${ENVIRONMENT}"
    else
      echo "The repository is connected, so this is not the link."
      echo "If the error named a permission, the operator needs"
      echo "roles/cloudbuild.builds.editor."
    fi
  } >&2
  exit 1
fi

cat <<DONE

Done. Pushing to ${BRANCH} now builds and deploys ${ENVIRONMENT} on its own.

  watch it     gcloud builds list --ongoing
  turn it off  deploy/auto-deploy.sh ${ENVIRONMENT} --off

_INVOKER is deliberately absent from the trigger: an automatic deploy should
not be able to change who may reach the service. The IAM policy already on it
stands, and IAP is carried through rather than re-decided.
DONE
