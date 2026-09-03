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
  gcloud builds triggers describe "${TRIGGER}" --region=global \
    --format='yaml(name, github.push.branch, disabled, substitutions)' 2>/dev/null \
    || echo "No trigger named ${TRIGGER}. Nothing deploys ${ENVIRONMENT} automatically."
  exit 0
fi

if [ "${ACTION}" = "off" ]; then
  gcloud builds triggers delete "${TRIGGER}" --region=global --quiet 2>/dev/null \
    && echo "Removed ${TRIGGER}. Pushes to ${BRANCH} no longer deploy anything." \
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

if ! gcloud secrets describe "${DB_SECRET}" >/dev/null 2>&1; then
  echo "The secret '${DB_SECRET}' does not exist yet." >&2
  echo "Run deploy/new-environment.sh ${ENVIRONMENT} first, and deploy once by hand." >&2
  exit 1
fi

# A trigger's own substitutions are frozen at creation, so replacing it is how
# it is updated. Nothing is lost: the history belongs to the builds, not to it.
gcloud builds triggers delete "${TRIGGER}" --region=global --quiet 2>/dev/null || true

echo "Creating ${TRIGGER}: push to ${BRANCH} -> deploy ${ENVIRONMENT}"
echo

# SHORT_SHA is not passed here. A trigger-fired build takes it from the commit
# that fired it, which is the whole reason it exists - and passing one would
# pin every automatic deploy to whatever was checked out the day this ran.
if ! gcloud builds triggers create github \
     --name="${TRIGGER}" \
     --region=global \
     --repo-owner="${REPO_OWNER}" \
     --repo-name="${REPO_NAME}" \
     --branch-pattern="^${BRANCH}\$" \
     --build-config=deploy/cloudbuild.sidecar.yaml \
     --description="Deploy ${ENVIRONMENT} on every push to ${BRANCH}" \
     --substitutions=_REGION="${REGION}",_REPO="${REPO}",_SERVICE="${SERVICE}",\
_MIGRATE_JOB="${MIGRATE_JOB}",_SQL_INSTANCE="${SQL_INSTANCE}",_DB_SECRET="${DB_SECRET}",\
_RUN_SA="${RUN_SA}",_NETWORK="${NETWORK}",_SUBNET="${SUBNET}",\
_MAX_INSTANCES="${MAX_INSTANCES}",_IAP=preserve; then
  cat >&2 <<'HELP'

The trigger was not created. The usual reason is that this repository has not
been connected to Cloud Build yet - a one-time step that installs the Cloud
Build GitHub App on the repository, and which needs someone who can authorise
that on the GitHub side:

  https://console.cloud.google.com/cloud-build/triggers  ->  Connect Repository

Choose the repository, then run this script again. If instead the error named
a permission, the operator needs roles/cloudbuild.builds.editor.
HELP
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
