#!/usr/bin/env bash
# Remove everything this deployment created, in dependency order.
#
# Run it when the demonstration is over or the credit runs low. The expensive
# mistake with a small budget is not a wrong flag during a demonstration - it is
# a Cloud SQL instance nobody remembered, billing every month for as long as the
# project exists, with an Artifact Registry holding image layers beside it.
#
#   ./deploy/teardown.sh            # list what exists
#   ./deploy/teardown.sh --delete   # delete it, after you type the project id
#
# Anything already gone is reported as gone rather than as an error, so it is
# safe to run twice.
#
# Left alone deliberately:
#   - enabled APIs, which cost nothing
#   - project-level IAM bindings, which may be in use by something else
# Both are named at the end so you can remove them by hand if you want to.

set -uo pipefail

PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-me-central2}"

# Both environments, and the names retired along the way: eaudit-frontend and
# eaudit-backend were the two-service arrangement, eaudit-ollama the model as a
# service of its own. A teardown that only knows the current names leaves the
# old ones billing, which is the failure mode this script exists to prevent.
SERVICES=(eaudit-app eaudit-dev eaudit-frontend eaudit-backend eaudit-ollama)
JOBS=(eaudit-migrate eaudit-seed eaudit-dev-migrate eaudit-dev-seed)
SQL_INSTANCE=eaudit-db
SECRETS=(eaudit-database-url eaudit-dev-database-url)
RUN_SA="eaudit-run@${PROJECT}.iam.gserviceaccount.com"
DEPLOYER_SA="eaudit-deployer@${PROJECT}.iam.gserviceaccount.com"
# What GitHub Actions authenticates as. Costs nothing to leave, and leaving it
# leaves a repository able to act in this project, which is worth removing
# deliberately rather than forgetting.
WIF_POOL=github
REPO=eaudit
NETWORK=eaudit-net
SUBNET=eaudit-subnet
PSA_RANGE=eaudit-psa-range

DELETE=0
[ "${1:-}" = "--delete" ] && DELETE=1

say() { printf '%s\n' "$*"; }
exists() { "$@" >/dev/null 2>&1; }

# Prints "  name ... present|gone", and in delete mode removes it.
handle() {
  local label="$1"; shift
  local check_cmd="$1"; shift
  local delete_cmd="$1"; shift

  if eval "$check_cmd" >/dev/null 2>&1; then
    if [ "$DELETE" = "1" ]; then
      printf '  %-46s deleting ... ' "$label"
      if eval "$delete_cmd" >/dev/null 2>&1; then say "done"; else say "FAILED"; fi
    else
      printf '  %-46s present\n' "$label"
    fi
  else
    printf '  %-46s gone\n' "$label"
  fi
}

say ""
say "Project: ${PROJECT}"
say "Region:  ${REGION}"
say ""

if [ -z "$PROJECT" ]; then
  say "No project set. Export PROJECT or run: gcloud config set project PROJECT_ID"
  exit 1
fi

if [ "$DELETE" = "1" ]; then
  say "This deletes the resources listed below."
  say ""
  say "  ${SQL_INSTANCE} holds every case, document and finding."
  say "  It is the one deletion here that destroys something rather than"
  say "  something rebuildable. There is no backup: the instance was created"
  say "  with --no-backup."
  say ""
  printf 'Type the project id to confirm: '
  read -r CONFIRM
  if [ "$CONFIRM" != "$PROJECT" ]; then
    say "Did not match. Nothing deleted."
    exit 1
  fi
  say ""
fi

say "Cloud Run services"
for s in "${SERVICES[@]}"; do
  handle "$s" \
    "gcloud run services describe $s --region $REGION" \
    "gcloud run services delete $s --region $REGION --quiet"
done

say ""
say "Cloud Run jobs"
for j in "${JOBS[@]}"; do
  handle "$j" \
    "gcloud run jobs describe $j --region $REGION" \
    "gcloud run jobs delete $j --region $REGION --quiet"
done

say ""
say "Cloud SQL   (the only resource that bills while nothing is happening)"
handle "$SQL_INSTANCE" \
  "gcloud sql instances describe $SQL_INSTANCE" \
  "gcloud sql instances delete $SQL_INSTANCE --quiet"

say ""
say "Secret Manager"
for s in "${SECRETS[@]}"; do
  handle "$s" \
    "gcloud secrets describe $s" \
    "gcloud secrets delete $s --quiet"
done

say ""
say "Service accounts"
for sa in "$RUN_SA" "$DEPLOYER_SA"; do
  handle "$sa" \
    "gcloud iam service-accounts describe $sa" \
    "gcloud iam service-accounts delete $sa --quiet"
done

say ""
say "Automatic deployment   (a trigger, or the identity a repository deploys as)"
for t in eaudit-dev-on-push eaudit-stable-on-push; do
  for r in global "$REGION"; do
    handle "$t ($r)" \
      "gcloud builds triggers describe $t --region=$r" \
      "gcloud builds triggers delete $t --region=$r --quiet"
  done
done
# The providers go before the pool that holds them.
handle "$WIF_POOL (workload identity)" \
  "gcloud iam workload-identity-pools describe $WIF_POOL --location=global" \
  "gcloud iam workload-identity-pools delete $WIF_POOL --location=global --quiet"

say ""
say "Artifact Registry   (image layers, a few GB)"
handle "$REPO" \
  "gcloud artifacts repositories describe $REPO --location $REGION" \
  "gcloud artifacts repositories delete $REPO --location $REGION --quiet"

# The peering must go before the range it reserved, and both before the network.
say ""
say "Private Services Access   (survives deleting the database)"
handle "servicenetworking peering on ${NETWORK}" \
  "gcloud services vpc-peerings list --network=$NETWORK --format='value(peering)' | grep -q ." \
  "gcloud services vpc-peerings delete --network=$NETWORK \
     --service=servicenetworking.googleapis.com --quiet"
handle "$PSA_RANGE" \
  "gcloud compute addresses describe $PSA_RANGE --global" \
  "gcloud compute addresses delete $PSA_RANGE --global --quiet"

say ""
say "Network"
handle "$SUBNET" \
  "gcloud compute networks subnets describe $SUBNET --region $REGION" \
  "gcloud compute networks subnets delete $SUBNET --region $REGION --quiet"
handle "$NETWORK" \
  "gcloud compute networks describe $NETWORK" \
  "gcloud compute networks delete $NETWORK --quiet"

say ""
if [ "$DELETE" = "1" ]; then
  say "Done."
else
  say "Nothing was deleted. Run with --delete to remove the above."
fi

say ""
say "Left alone, and yours to remove by hand if you want to:"
say ""
say "  Project IAM bindings added during deployment. They may be shared with"
say "  something else in this project, so removing them is a decision rather"
say "  than cleanup:"
say ""
say "    roles/run.invoker, roles/run.viewer   domain:<your-domain>"
say "    roles/run.invoker                     your own account"
say "    roles/run.admin and others            the Cloud Build identity"
say ""
say "  Enabled APIs. They cost nothing while unused."
say ""
say "  If you want to stop the bill without losing the data, stop the database"
say "  instead of deleting it:"
say ""
say "    gcloud sql instances patch ${SQL_INSTANCE} --activation-policy=NEVER"
say "    gcloud sql instances patch ${SQL_INSTANCE} --activation-policy=ALWAYS"
say ""
