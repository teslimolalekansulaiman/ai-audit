# What distinguishes one deployment from another, and nothing else.
#
# Sourced by deploy.sh and new-environment.sh with ENVIRONMENT set. Everything
# not named here - the project, the region, the SQL instance, the runtime
# service account, the VPC - is identical across environments and is discovered
# at run time rather than written down, because a value written down in two
# places is a value that will disagree with itself.
#
# Adding a third environment is adding a block here.

case "${ENVIRONMENT}" in
  stable)
    # The deployment the team has the link to. Its name is unchanged from
    # before there were two of them, so the URL people already hold keeps
    # working - renaming a Cloud Run service does not move its URL, it
    # abandons it.
    BRANCH=main
    SERVICE=eaudit-app
    DB_NAME=audit
    DB_USER=audit
    DB_SECRET=eaudit-database-url
    MIGRATE_JOB=eaudit-migrate
    SEED_JOB=eaudit-seed
    MAX_INSTANCES=3
    ;;
  dev)
    # Where a branch goes to be looked at. One instance at most: it exists to
    # be tried, not to serve a room, and a runaway here should not be able to
    # take three instances' worth of CPU alongside stable.
    BRANCH=staging
    SERVICE=eaudit-dev
    DB_NAME=audit_dev
    DB_USER=audit_dev
    DB_SECRET=eaudit-dev-database-url
    MIGRATE_JOB=eaudit-dev-migrate
    SEED_JOB=eaudit-dev-seed
    MAX_INSTANCES=1
    ;;
  *)
    echo "Unknown environment '${ENVIRONMENT}'. Known: stable, dev." >&2
    exit 2
    ;;
esac

# Shared, and discovered rather than exported: a shell variable set in an
# earlier Cloud Shell session is gone after a reconnect, and an empty value
# passed to a build replaces the build's own default rather than falling back
# to it. That failure mode has cost enough time already.
REGION="${REGION:-me-central2}"
SQL_INSTANCE_NAME="${SQL_INSTANCE_NAME:-eaudit-db}"
NETWORK="${NETWORK:-eaudit-net}"
SUBNET="${SUBNET:-eaudit-subnet}"
REPO="${REPO:-eaudit}"

PROJECT="$(gcloud config get-value project 2>/dev/null)"
if [ -z "${PROJECT}" ] || [ "${PROJECT}" = "(unset)" ]; then
  echo "No project is set. Run: gcloud config set project PROJECT_ID" >&2
  exit 2
fi

RUN_SA="eaudit-run@${PROJECT}.iam.gserviceaccount.com"
if ! gcloud iam service-accounts describe "${RUN_SA}" >/dev/null 2>&1; then
  echo "WARNING: ${RUN_SA} does not exist; the service will run as the" >&2
  echo "         default compute account, which carries project Editor." >&2
  RUN_SA=""
fi
