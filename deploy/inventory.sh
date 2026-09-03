#!/usr/bin/env bash
#
# What actually exists, queried rather than remembered.
#
#   deploy/inventory.sh
#
# deploy/INFRASTRUCTURE.md describes the design and the reasons; this prints the
# live state. Where they disagree, this is right - a document goes stale the
# first time somebody changes something and does not edit it.
#
# Read-only, and prints no secret values: secrets appear by name and version
# count, never by content. Safe to run in front of anyone and safe to paste
# into a handover note.
set -uo pipefail

REGION="${REGION:-me-central2}"
PROJECT="$(gcloud config get-value project 2>/dev/null)"
if [ -z "${PROJECT}" ] || [ "${PROJECT}" = "(unset)" ]; then
  echo "No project set. Run: gcloud config set project PROJECT_ID" >&2
  exit 2
fi
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)' 2>/dev/null)"

h() { printf '\n\033[1m== %s ==\033[0m\n' "$1"; }

echo "project  ${PROJECT} (${PROJECT_NUMBER})"
echo "region   ${REGION}"
echo "as       $(gcloud config get-value account 2>/dev/null)"

h "Cloud Run services"
gcloud run services list --region "${REGION}" \
  --format='table(metadata.name, status.url, status.latestReadyRevisionName)' 2>&1

h "Which revision serves, and what it runs"
for svc in $(gcloud run services list --region "${REGION}" --format='value(metadata.name)' 2>/dev/null); do
  echo "--- ${svc}"
  gcloud run services describe "${svc}" --region "${REGION}" --format="value[separator='
  '](
    'containers: ' || join(spec.template.spec.containers[].image, ', '),
    'runs as:    ' || spec.template.spec.serviceAccountName,
    'concurrency:' || spec.template.spec.containerConcurrency,
    'IAP:        ' || metadata.annotations['run.googleapis.com/iap-enabled'])" 2>&1 | sed 's/^/  /'
done

h "Who may invoke each service"
for svc in $(gcloud run services list --region "${REGION}" --format='value(metadata.name)' 2>/dev/null); do
  echo "--- ${svc}"
  gcloud run services get-iam-policy "${svc}" --region "${REGION}" \
    --flatten='bindings[].members' \
    --format='table[no-heading](bindings.role, bindings.members)' 2>&1 | sed 's/^/  /'
done

h "Cloud Run jobs"
gcloud run jobs list --region "${REGION}" --format='table(metadata.name)' 2>&1

h "Cloud SQL"
gcloud sql instances list \
  --format='table(name, databaseVersion, settings.tier, settings.edition, settings.activationPolicy, region)' 2>&1
for inst in $(gcloud sql instances list --format='value(name)' 2>/dev/null); do
  echo "--- databases on ${inst}"
  gcloud sql databases list --instance="${inst}" --format='value(name)' 2>&1 | sed 's/^/  /'
  echo "--- users on ${inst}"
  gcloud sql users list --instance="${inst}" --format='value(name)' 2>&1 | sed 's/^/  /'
done

# Names and version counts only. The values are the whole point of a secret.
h "Secrets (names only)"
for s in $(gcloud secrets list --format='value(name)' 2>/dev/null); do
  n="$(gcloud secrets versions list "$s" --format='value(name)' 2>/dev/null | wc -l | tr -d ' ')"
  echo "  ${s}  (${n} version(s))"
done

h "Service accounts and what they hold"
gcloud iam service-accounts list --format='table(email, displayName)' 2>&1
echo
for sa in $(gcloud iam service-accounts list --format='value(email)' 2>/dev/null); do
  roles="$(gcloud projects get-iam-policy "${PROJECT}" \
    --flatten='bindings[].members' \
    --filter="bindings.members:serviceAccount:${sa}" \
    --format='value(bindings.role)' 2>/dev/null | paste -sd', ' -)"
  echo "  ${sa}"
  echo "      ${roles:-（no project-level roles）}"
done

h "Network"
gcloud compute networks list --format='table(name, subnet_mode)' 2>&1
gcloud compute networks subnets list --regions "${REGION}" \
  --format='table(name, network, ipCidrRange, privateIpGoogleAccess)' 2>&1
echo "--- private service access"
gcloud compute addresses list --global --format='table(name, address, prefixLength, purpose)' 2>&1

h "Images"
gcloud artifacts repositories list --location "${REGION}" --format='table(name, format)' 2>&1
for repo in $(gcloud artifacts repositories list --location "${REGION}" --format='value(name)' 2>/dev/null); do
  echo "--- ${repo##*/}"
  gcloud artifacts docker images list "${REGION}-docker.pkg.dev/${PROJECT}/${repo##*/}" \
    --include-tags --format='table[no-heading](package, tags, updateTime.date("%Y-%m-%d"))' 2>&1 \
    | sed 's/^/  /' | head -20
done

h "Automatic deployment"
echo "--- Cloud Build triggers"
gcloud builds triggers list --region=global --format='table[no-heading](name, github.push.branch, disabled)' 2>&1 | sed 's/^/  /'
echo "--- workload identity (what GitHub Actions authenticates as)"
gcloud iam workload-identity-pools list --location=global --format='table[no-heading](name, state)' 2>&1 | sed 's/^/  /'
for pool in $(gcloud iam workload-identity-pools list --location=global --format='value(name)' 2>/dev/null); do
  gcloud iam workload-identity-pools providers list --location=global \
    --workload-identity-pool="${pool##*/}" \
    --format='table[no-heading](name, oidc.issuerUri, attributeCondition)' 2>&1 | sed 's/^/    /'
done

h "Recent builds"
gcloud builds list --limit=5 \
  --format='table[no-heading](id.slice(:8), status, createTime.date("%Y-%m-%d %H:%M"), substitutions._SERVICE)' 2>&1 \
  | sed 's/^/  /'

h "The only thing billing while idle"
gcloud sql instances list --format='value(name, settings.activationPolicy)' 2>&1 | sed 's/^/  /'
echo
echo "  Park it between sessions:"
echo "    gcloud sql instances patch eaudit-db --activation-policy=NEVER"
