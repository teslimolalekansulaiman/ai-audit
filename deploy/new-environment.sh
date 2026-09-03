#!/usr/bin/env bash
#
# Create the database an environment deploys against. Run once per environment.
#
#   deploy/new-environment.sh dev
#
# A database and a user on the *existing* Cloud SQL instance, not a new
# instance: Cloud SQL bills per instance and it is the only thing in this
# project that cannot scale to zero, so a second one would double the idle
# bill to isolate data that a separate database already isolates.
#
# What that buys and what it does not. Dev migrations, dev seeds and dev
# uploads cannot reach the stable data - they are a different database with a
# different credential. Capacity is still shared: a heavy query on dev competes
# with stable for one small instance. And Cloud SQL grants its users
# cloudsqlsuperuser, so this is separation of data, not a security boundary
# between two people. Both are the right trade for synthetic demonstration
# data and would not be for anything real.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

ENVIRONMENT="${1:-}"
if [ -z "${ENVIRONMENT}" ]; then
  echo "Usage: deploy/new-environment.sh <stable|dev>" >&2
  exit 2
fi

# shellcheck source=environments.sh
. "${HERE}/environments.sh"

SQL_INSTANCE="$(gcloud sql instances describe "${SQL_INSTANCE_NAME}" \
  --format='value(connectionName)' 2>/dev/null || true)"
if [ -z "${SQL_INSTANCE}" ]; then
  echo "Cannot find the Cloud SQL instance '${SQL_INSTANCE_NAME}'." >&2
  exit 1
fi

if gcloud secrets describe "${DB_SECRET}" >/dev/null 2>&1; then
  echo "The secret '${DB_SECRET}' already exists, so this environment is set up."
  echo "Deploy it:  deploy/deploy.sh ${ENVIRONMENT}"
  exit 0
fi

echo "Creating the '${DB_NAME}' database and the '${DB_USER}' user on ${SQL_INSTANCE_NAME}."
echo

# Generated, not chosen. Nobody needs to know this: the application reads it
# from Secret Manager and no person ever types it. A password that is never
# typed is never mistyped into a chat window, an email or a commit - and the
# README's own instruction to do all of this in one shell session, or write an
# empty password into the secret, stops applying.
DB_PASS="$(openssl rand -base64 33 | tr -d '\n=+/' | cut -c1-32)"
if [ "${#DB_PASS}" -lt 24 ]; then
  echo "Could not generate a password. Is openssl present?" >&2
  exit 1
fi

gcloud sql databases create "${DB_NAME}" --instance="${SQL_INSTANCE_NAME}" --quiet
gcloud sql users create "${DB_USER}" --instance="${SQL_INSTANCE_NAME}" \
  --password="${DB_PASS}" --quiet

# The Cloud SQL socket, not the private IP: the application and the migration
# job both reach the database through the connector, which authenticates by IAM.
printf '%s' "postgresql+psycopg://${DB_USER}:${DB_PASS}@/${DB_NAME}?host=/cloudsql/${SQL_INSTANCE}" \
  | gcloud secrets create "${DB_SECRET}" --data-file=- --quiet
unset DB_PASS

# The runtime account has to be able to open this secret, or the service
# starts, reads it, fails, and reports a database error rather than a
# permissions one.
#
# Usually it already can: setup grants secretmanager.secretAccessor on the
# *project*, which covers every secret in it including one created a minute
# ago. So the project is checked first - and where the grant is there, binding
# the secret individually adds nothing and needs a permission
# (secretmanager.secrets.setIamPolicy) that a project Editor does not hold.
#
# Which is why a refusal here is reported and not fatal. Everything that
# matters - the database, the user, the secret - already exists at this point,
# and exiting non-zero over a binding that was not needed would read as though
# none of it had worked.
if [ -n "${RUN_SA}" ]; then
  if gcloud projects get-iam-policy "${PROJECT}" \
       --flatten="bindings[].members" \
       --filter="bindings.role:roles/secretmanager.secretAccessor" \
       --format="value(bindings.members)" 2>/dev/null \
       | grep -q "serviceAccount:${RUN_SA}"; then
    echo "${RUN_SA} can read secrets project-wide; no binding needed."
  elif gcloud secrets add-iam-policy-binding "${DB_SECRET}" \
         --member="serviceAccount:${RUN_SA}" \
         --role=roles/secretmanager.secretAccessor --quiet --format=none; then
    echo "Granted ${RUN_SA} access to ${DB_SECRET}."
  else
    echo
    echo "WARNING: could not grant ${RUN_SA} access to ${DB_SECRET}, and it has"
    echo "no project-wide grant either. The service will fail to start. Ask for"
    echo "one of these:"
    echo
    echo "  gcloud secrets add-iam-policy-binding ${DB_SECRET} \\"
    echo "    --member=serviceAccount:${RUN_SA} \\"
    echo "    --role=roles/secretmanager.secretAccessor"
    echo
  fi
fi

cat <<DONE

Done. '${DB_NAME}' exists and '${DB_SECRET}' holds the connection string.
The password was generated here, written straight into Secret Manager, and
never printed - rotate it with 'gcloud sql users set-password' and a new
secret version if it ever needs to change.

Next:  deploy/deploy.sh ${ENVIRONMENT}
DONE
