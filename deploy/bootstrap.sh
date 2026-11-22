#!/usr/bin/env bash
#
# One-time project bootstrap: everything the deploy cannot do for itself.
#
#   deploy/bootstrap.sh            # shows what it would create, then asks
#   deploy/bootstrap.sh --yes      # no prompt
#
# This covers sections 3, 4 and 6 of deploy/README.md - the APIs, the network,
# the Cloud SQL instance and the two identities. It deliberately stops short of
# the database, the user and the connection-string secret, because
# deploy/new-environment.sh already creates those per environment and generates
# a password nobody has to type.
#
# Every step checks before it creates, so re-running this is safe and is the
# normal way to finish a bootstrap that stopped half way.
#
# The defaults are the names deploy/environments.sh already looks for, so a
# bootstrap left alone needs no edits anywhere afterwards. Override any of them
# in the environment, and pass the same values to the deploy.
set -euo pipefail

ASSUME_YES=false
case "${1:-}" in
  --yes|-y) ASSUME_YES=true ;;
  "")       ;;
  *)        echo "Usage: deploy/bootstrap.sh [--yes]" >&2; exit 2 ;;
esac

PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}"
REGION="${REGION:-me-central2}"
NETWORK="${NETWORK:-eaudit-net}"
SUBNET="${SUBNET:-eaudit-subnet}"
SUBNET_RANGE="${SUBNET_RANGE:-10.20.0.0/24}"
PSA_RANGE="${PSA_RANGE:-eaudit-psa-range}"
PSA_ADDRESS="${PSA_ADDRESS:-10.60.0.0}"
PSA_PREFIX="${PSA_PREFIX:-16}"
SQL_INSTANCE_NAME="${SQL_INSTANCE_NAME:-eaudit-db}"
SQL_TIER="${SQL_TIER:-db-f1-micro}"
SQL_STORAGE="${SQL_STORAGE:-10GB}"

if [ -z "${PROJECT}" ] || [ "${PROJECT}" = "(unset)" ]; then
  echo "No project is set. Run: gcloud config set project PROJECT_ID" >&2
  exit 2
fi

RUN_SA="eaudit-run@${PROJECT}.iam.gserviceaccount.com"

step() { echo; echo "=== $* ==="; }
have() { "$@" >/dev/null 2>&1; }

cat <<EOF

Bootstrapping project ${PROJECT} in ${REGION}.

  APIs            run, sqladmin, artifactregistry, cloudbuild,
                  secretmanager, compute, servicenetworking, iam
  Network         ${NETWORK} (custom mode)
  Subnet          ${SUBNET}  ${SUBNET_RANGE}  private Google access on
  PSA range       ${PSA_RANGE}  ${PSA_ADDRESS}/${PSA_PREFIX}
  Cloud SQL       ${SQL_INSTANCE_NAME}  Postgres 16  ${SQL_TIER}  ${SQL_STORAGE}
                  private IP only, Enterprise edition, no backups
  Runtime account ${RUN_SA}
                  cloudsql.client, secretmanager.secretAccessor
  Build account   whichever of the two exists, six roles

The Cloud SQL instance is the only thing here that bills while idle. Stop it
between sessions with:
  gcloud sql instances patch ${SQL_INSTANCE_NAME} --activation-policy=NEVER

EOF

if [ "${ASSUME_YES}" != true ]; then
  read -r -p "Create these in ${PROJECT}? [y/N] " reply
  case "${reply}" in [yY]*) ;; *) echo "Nothing was created."; exit 0 ;; esac
fi

# --- APIs -------------------------------------------------------------------
# Idempotent by nature: enabling an enabled API is a no-op, so this is not
# guarded. servicenetworking is the one that is easy to miss - it is what the
# PSA peering below is made through, and without it the peering fails with a
# message about the service rather than about the API.
step "Enabling APIs"
gcloud services enable run.googleapis.com sqladmin.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com \
  secretmanager.googleapis.com compute.googleapis.com \
  servicenetworking.googleapis.com iam.googleapis.com --project="${PROJECT}"

# --- Identities -------------------------------------------------------------
# Before the network and the database, because this is the step that must not
# be the one that gets cut off. Everything below it takes minutes - the Cloud
# SQL instance alone is most of this script's wall clock - and a shell that
# dies in the middle of that used to leave a project holding every resource
# and none of the grants. Which looks finished, and fails eight minutes into
# the next build, naming a permission rather than a truncated run.
#
# It depends on nothing above it but the APIs, so it costs nothing to move.
#
# What the service runs as. Skip this and Cloud Run uses the default compute
# account, which carries project Editor: a flaw in the container would be a flaw
# in the project. This one opens the database and reads one secret.
#
# The name is not free: deploy/environments.sh looks for exactly this address,
# and where it cannot find it the deploy warns and continues as project Editor.
step "Runtime account ${RUN_SA}"
if have gcloud iam service-accounts describe "${RUN_SA}" --project="${PROJECT}"; then
  echo "already exists."
else
  gcloud iam service-accounts create eaudit-run \
    --display-name="e-Audit runtime" --project="${PROJECT}"
fi

for role in cloudsql.client secretmanager.secretAccessor; do
  gcloud projects add-iam-policy-binding "${PROJECT}" \
    --member="serviceAccount:${RUN_SA}" --role="roles/${role}" \
    --condition=None --format=none --quiet
  echo "  roles/${role}"
done

# --- Network ----------------------------------------------------------------
# Cloud Run needs a subnet to attach to, and many organisations disable default
# network creation, so this does not assume `default` exists.
step "Network ${NETWORK}"
if have gcloud compute networks describe "${NETWORK}" --project="${PROJECT}"; then
  echo "already exists."
else
  gcloud compute networks create "${NETWORK}" --subnet-mode=custom \
    --project="${PROJECT}"
fi

# --enable-private-ip-google-access is required, not optional: the service
# routes all egress through the VPC, and without this the VPC cannot reach
# Google's own APIs. The symptom is a service that starts and then fails
# everything, which reads as a broken build rather than a routing setting.
step "Subnet ${SUBNET}"
if have gcloud compute networks subnets describe "${SUBNET}" \
     --region="${REGION}" --project="${PROJECT}"; then
  echo "already exists."
  # A subnet this script created has private Google access on. One that was
  # already here was made by somebody else, to suit something else, and may
  # not - which is the failure worth catching now rather than later: the
  # service starts, reaches nothing, and reports it as everything being
  # broken instead of as a routing setting.
  _pga="$(gcloud compute networks subnets describe "${SUBNET}" \
            --region="${REGION}" --project="${PROJECT}" \
            --format='value(privateIpGoogleAccess)' 2>/dev/null || true)"
  if [ "${_pga}" != "True" ]; then
    echo >&2
    echo "Stopping: ${SUBNET} does not have private Google access on, and the" >&2
    echo "service routes all egress through this VPC - so it would reach none" >&2
    echo "of Google's own APIs. Turn it on, then run this again:" >&2
    echo >&2
    echo "  gcloud compute networks subnets update ${SUBNET} \\" >&2
    echo "    --region=${REGION} --enable-private-ip-google-access" >&2
    echo >&2
    echo "It is an existing subnet, so this changes something you did not" >&2
    echo "create. Check nothing else on it depends on that being off." >&2
    exit 1
  fi
  echo "private Google access: on."
else
  gcloud compute networks subnets create "${SUBNET}" \
    --network="${NETWORK}" --region="${REGION}" --range="${SUBNET_RANGE}" \
    --enable-private-ip-google-access --project="${PROJECT}"
fi

# --- Private Service Access -------------------------------------------------
# A Cloud SQL instance on a private IP takes that IP from a range the project
# lends to Google, peered into the VPC. Nothing in the deploy creates this, and
# without it the instance create is refused.
step "PSA range ${PSA_RANGE}"
if have gcloud compute addresses describe "${PSA_RANGE}" --global \
     --project="${PROJECT}"; then
  echo "already exists."
else
  gcloud compute addresses create "${PSA_RANGE}" --global \
    --purpose=VPC_PEERING --addresses="${PSA_ADDRESS}" \
    --prefix-length="${PSA_PREFIX}" --network="${NETWORK}" \
    --project="${PROJECT}"
fi

step "PSA peering on ${NETWORK}"
# What this network already lends to service networking. In a project made for
# this deployment that is nothing; in one that was already here it may be the
# ranges of a Cloud SQL instance, a Memorystore or a private service somebody
# else depends on.
#
# That distinction is the whole of this step. `update --ranges` SETS the list
# rather than adding to it, so passing our range alone would take theirs away
# and cut off whatever was using them. So the existing ranges are read and ours
# is appended to them.
_peered="$(gcloud services vpc-peerings list --network="${NETWORK}" \
             --service=servicenetworking.googleapis.com --project="${PROJECT}" \
             --format='value[delimiter=","](reservedPeeringRanges)' 2>/dev/null || true)"

if printf '%s' "${_peered}" | tr ',' '\n' | grep -qx "${PSA_RANGE}"; then
  echo "already peered."
elif [ -z "${_peered}" ]; then
  echo "no peering yet; creating one."
  gcloud services vpc-peerings connect \
    --service=servicenetworking.googleapis.com \
    --ranges="${PSA_RANGE}" --network="${NETWORK}" --project="${PROJECT}"
else
  echo "peering exists, holding: ${_peered}"
  echo "adding ${PSA_RANGE} to it, keeping the rest."
  gcloud services vpc-peerings update \
    --service=servicenetworking.googleapis.com \
    --ranges="${_peered},${PSA_RANGE}" --network="${NETWORK}" --project="${PROJECT}"
fi

# --- Cloud SQL --------------------------------------------------------------
# --edition=ENTERPRISE is load-bearing. Without it the instance defaults to
# Enterprise Plus, which rejects shared-core tiers and directs you to
# db-perf-optimized-N-* - roughly $290/month.
#
# --no-assign-ip requires --network. On its own it leaves the instance with no
# connectivity at all and the create is refused.
#
# The extensions look after themselves: the corpus needs vector and pg_trgm,
# and migration 0026 issues CREATE EXTENSION IF NOT EXISTS for both.
step "Cloud SQL instance ${SQL_INSTANCE_NAME}"
if have gcloud sql instances describe "${SQL_INSTANCE_NAME}" --project="${PROJECT}"; then
  echo "already exists."
else
  echo "This takes several minutes."
  gcloud sql instances create "${SQL_INSTANCE_NAME}" \
    --database-version=POSTGRES_16 --tier="${SQL_TIER}" --edition=ENTERPRISE \
    --region="${REGION}" --storage-size="${SQL_STORAGE}" --no-backup \
    --network="${NETWORK}" --no-assign-ip --project="${PROJECT}"
fi

# --- Build account ----------------------------------------------------------
# Which account the build runs as depends on the project's age: Google no
# longer creates PROJECT_NUMBER@cloudbuild for newer projects, and granting to
# the legacy address instead lands the roles on a principal that does not
# exist - which surfaces as a permission error with no obvious cause. So this
# is discovered rather than assumed.
step "Build account"
NUMBER="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)')"
BUILD_SA=""
for candidate in "${NUMBER}-compute@developer.gserviceaccount.com" \
                 "${NUMBER}@cloudbuild.gserviceaccount.com"; do
  if have gcloud iam service-accounts describe "${candidate}" --project="${PROJECT}"; then
    BUILD_SA="${candidate}"
    break
  fi
done

if [ -z "${BUILD_SA}" ]; then
  echo "WARNING: found neither build account. The build will be refused when it" >&2
  echo "tries to deploy. Find it with:" >&2
  echo "  gcloud iam service-accounts list --format='value(email)'" >&2
  echo "then grant it the six roles listed in deploy/README.md section 6." >&2
else
  echo "${BUILD_SA}"
  # run.admin creates and replaces the service; iam.serviceAccountUser assigns
  # the runtime account; compute.networkUser attaches the subnet; and
  # logging.logWriter matters because the build configs set CLOUD_LOGGING_ONLY,
  # so a build whose identity cannot write logs fails immediately with a
  # message about log storage rather than about permissions.
  for role in run.admin iam.serviceAccountUser cloudsql.client \
              secretmanager.secretAccessor compute.networkUser logging.logWriter; do
    gcloud projects add-iam-policy-binding "${PROJECT}" \
      --member="serviceAccount:${BUILD_SA}" --role="roles/${role}" \
      --condition=None --format=none --quiet
    echo "  roles/${role}"
  done
fi

cat <<EOF

=== Done ===

The project is bootstrapped. Nothing above holds a password, and no secret was
created here.

Next, per environment:

  deploy/new-environment.sh uat    the database, its user and the
                                   connection-string secret
  deploy/deploy.sh uat             the image repository, both images, the
                                   migration, and the service

Then, to put the service behind IAP, the build in deploy/cloudbuild.iap.yaml.

If you changed any name above, pass the same values to the deploy - the ones
deploy/environments.sh expects by default are ${NETWORK}, ${SUBNET},
${SQL_INSTANCE_NAME}, and region ${REGION}.
EOF
