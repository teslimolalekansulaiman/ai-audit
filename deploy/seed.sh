#!/usr/bin/env bash
#
# Load the demonstration taxpayers into one environment.
#
#   deploy/seed.sh dev
#
# Ten illustrative taxpayers with empty cases. A no-op once cases exist, so
# running it twice is safe. Deliberately not part of a deploy: it writes data,
# and a deployment that writes data is one nobody can run without thinking.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${HERE}/.." && pwd)"

ENVIRONMENT="${1:-}"
if [ -z "${ENVIRONMENT}" ]; then
  echo "Usage: deploy/seed.sh <stable|dev>" >&2
  exit 2
fi

# shellcheck source=environments.sh
. "${HERE}/environments.sh"

SHA="$(git -C "${ROOT}" rev-parse --short HEAD)"
SQL_INSTANCE="$(gcloud sql instances describe "${SQL_INSTANCE_NAME}" \
  --format='value(connectionName)')"

# The image the deploy pushed, so the seed runs exactly the code that is
# serving. A commit that was never deployed has no image to pull.
if [ "${ENVIRONMENT}" = "stable" ]; then
  echo "Seeding the deployment your team has the link to."
  read -r -p "Type the environment name to continue: " CONFIRM
  [ "${CONFIRM}" = "stable" ] || { echo "Nothing was seeded."; exit 1; }
fi

gcloud builds submit "${ROOT}" --config "${HERE}/cloudbuild.seed.yaml" \
  --substitutions=SHORT_SHA="${SHA}",_REGION="${REGION}",_REPO="${REPO}",\
_SERVICE="${SERVICE}",_SEED_JOB="${SEED_JOB}",_SQL_INSTANCE="${SQL_INSTANCE}",\
_DB_SECRET="${DB_SECRET}",_RUN_SA="${RUN_SA}",_NETWORK="${NETWORK}",_SUBNET="${SUBNET}"
