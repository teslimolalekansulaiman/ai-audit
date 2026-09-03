#!/usr/bin/env bash
#
# Let this repository deploy dev, without a Cloud Build repository connection.
#
#   deploy/setup-github-actions.sh
#
# Run once. It configures the Google side of workload identity federation and
# fills the two resulting names into .github/workflows/deploy-dev.yml, which
# you then commit.
#
# Why this rather than a Cloud Build trigger: a trigger needs the repository
# linked to the project, and for a repository under a personal GitHub account
# only its owner can make that link - a collaborator cannot, whatever the owner
# installs. Actions runs inside the repository, so there is nothing to link.
#
# Why federation rather than a service-account key: a key in a repository
# secret is a credential that never expires, that anyone with repository admin
# can read out, and whose use is invisible from here. Federation issues a token
# that lasts minutes, is bound to this repository by a condition Google
# enforces, and leaves nothing behind to steal.
#
# What the deploying identity may do is listed below and is deliberately not
# Editor: it may start builds, upload the source it builds, and read the few
# things deploy.sh looks up. The build itself still runs as the Cloud Build
# account, which is where the real authority lives - so this grant does not
# widen what a build can do, only who may ask for one.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${HERE}/.." && pwd)"

ENVIRONMENT=dev
# shellcheck source=environments.sh
. "${HERE}/environments.sh"

PROJECT_NUMBER="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)')"

ORIGIN="$(git -C "${ROOT}" remote get-url origin)"
REPO_PATH="${ORIGIN#*github.com[:/]}"
REPO_PATH="${REPO_PATH%.git}"

POOL=github
PROVIDER=github-oidc
DEPLOYER="eaudit-deployer@${PROJECT}.iam.gserviceaccount.com"
WORKFLOW="${ROOT}/.github/workflows/deploy-dev.yml"

echo "Project ${PROJECT} (${PROJECT_NUMBER}), repository ${REPO_PATH}."
echo

gcloud services enable iamcredentials.googleapis.com sts.googleapis.com --quiet

if ! gcloud iam workload-identity-pools describe "${POOL}" --location=global >/dev/null 2>&1; then
  gcloud iam workload-identity-pools create "${POOL}" --location=global \
    --display-name="GitHub" --quiet
fi

# The attribute condition is the security boundary, and it is not optional.
# Without it any GitHub repository anywhere could present a token and be
# accepted - the provider trusts GitHub's issuer, and every repository on
# GitHub gets tokens from that same issuer.
if ! gcloud iam workload-identity-pools providers describe "${PROVIDER}" \
     --location=global --workload-identity-pool="${POOL}" >/dev/null 2>&1; then
  gcloud iam workload-identity-pools providers create-oidc "${PROVIDER}" \
    --location=global --workload-identity-pool="${POOL}" \
    --display-name="GitHub OIDC" \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
    --attribute-condition="assertion.repository=='${REPO_PATH}'" \
    --quiet
fi

if ! gcloud iam service-accounts describe "${DEPLOYER}" >/dev/null 2>&1; then
  gcloud iam service-accounts create eaudit-deployer \
    --display-name="e-Audit deployer (GitHub Actions)" --quiet
fi

# Start a build, and read what deploy.sh looks up before submitting one.
# Not Editor: a workflow file is easier to change than a permission is to
# notice, so what it can reach is worth keeping small.
#
# serviceusage.serviceUsageConsumer is the one that is not obvious. Without it
# `gcloud builds submit` fails with a message about the staging bucket -
# "forbidden from accessing the bucket ... or if the user has the
# serviceusage.services.use permission" - which reads as a storage problem and
# is not one. Calling an API against a project needs permission to use that
# project's quota, and this is that permission.
#
# iam.serviceAccountViewer only so environments.sh can confirm the runtime
# account exists. It cannot change one, and cannot act as one.
for role in cloudbuild.builds.editor serviceusage.serviceUsageConsumer \
            iam.serviceAccountViewer cloudsql.viewer run.viewer secretmanager.viewer; do
  gcloud projects add-iam-policy-binding "${PROJECT}" \
    --member="serviceAccount:${DEPLOYER}" --role="roles/${role}" \
    --condition=None --format=none --quiet
done

# The source tarball goes here. storage.admin and not objectAdmin, which was
# the first attempt and is not enough: `gcloud builds submit` reads the bucket
# itself before uploading, and objectAdmin carries no storage.buckets.get. The
# refusal then names the bucket without saying which permission on it was
# wanted, so it looks identical to having no access at all.
#
# Scoped to this one bucket, which is what keeps admin on it reasonable: it
# holds build sources and nothing else, and the alternative - the same role
# across the project - would cover everything else kept in Cloud Storage.
# On the project, and this one cannot be scoped to the bucket.
#
# `gcloud builds submit` does not read the staging bucket - it calls
# buckets.insert first, "create if it does not exist", and reads the 409 that
# comes back as proof the bucket is there. Creating a bucket is a permission on
# the project, so a caller holding storage.admin on the bucket itself gets 403
# where it expected 409, and gcloud reports that as
#
#   The user is forbidden from accessing the bucket [..._cloudbuild].
#
# which describes reading and was produced by a failed write. `gcloud storage
# buckets describe` on the same bucket, as the same account, succeeds - that is
# how this was finally established, after three rounds of granting what the
# message asked for.
#
# Wider than one would like: it is admin over every bucket in the project. A
# custom role holding storage.buckets.create alongside the object permissions
# would be tighter, and needs iam.roleAdmin to create. Worth doing if anything
# but build sources ever lands in this project's storage.
gcloud projects add-iam-policy-binding "${PROJECT}" \
  --member="serviceAccount:${DEPLOYER}" --role=roles/storage.admin \
  --condition=None --format=none --quiet

# Starting a build means running one as the build service account, and acting
# as a service account is a permission on that account. Without it the source
# uploads and the submit is refused - "caller does not have permission to act
# as service account", naming it by a numeric id rather than an address.
#
# Which account that is depends on the project's age: newer projects have no
# PROJECT_NUMBER@cloudbuild address and build as the compute default instead.
# Granted on whichever exist, and scoped to the account rather than the
# project, so this permits acting as the build identity and nothing else.
for build_sa in "${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
                "${PROJECT_NUMBER}@cloudbuild.gserviceaccount.com"; do
  if gcloud iam service-accounts describe "$build_sa" >/dev/null 2>&1; then
    gcloud iam service-accounts add-iam-policy-binding "$build_sa" \
      --member="serviceAccount:${DEPLOYER}" \
      --role=roles/iam.serviceAccountUser --format=none --quiet \
      && echo "May act as $build_sa." \
      || echo "WARNING: could not grant actAs on $build_sa."
  fi
done

# Only this repository may act as the deployer. attribute.repository is the
# value the provider mapped and the condition already restricted, so this is
# the second of two locks rather than the only one.
PRINCIPAL="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/attribute.repository/${REPO_PATH}"
gcloud iam service-accounts add-iam-policy-binding "${DEPLOYER}" \
  --role=roles/iam.workloadIdentityUser --member="${PRINCIPAL}" \
  --format=none --quiet

PROVIDER_RESOURCE="projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/providers/${PROVIDER}"

# Names, not credentials: both are safe in a committed file, and the workflow
# needs them before it can ask for anything.
if [ -f "${WORKFLOW}" ]; then
  sed -i "s|workload_identity_provider: .*|workload_identity_provider: ${PROVIDER_RESOURCE}|" "${WORKFLOW}"
  sed -i "s|service_account: .*|service_account: ${DEPLOYER}|" "${WORKFLOW}"
  sed -i "s|CLOUDSDK_CORE_PROJECT: .*|CLOUDSDK_CORE_PROJECT: ${PROJECT}|" "${WORKFLOW}"
  echo
  echo "Filled these into .github/workflows/deploy-dev.yml:"
else
  echo
  echo "No workflow file found. Put these into it yourself:"
fi
echo "  workload_identity_provider: ${PROVIDER_RESOURCE}"
echo "  service_account: ${DEPLOYER}"

cat <<DONE

If the workflow file changed, commit it. Then any push to the dev branch
deploys, and the push itself is the first one:

  git add .github/workflows/deploy-dev.yml
  git commit -m "Deploy dev from GitHub Actions"
  git push origin dev

Where it was already correct there is nothing to commit, and an empty commit
is enough to trigger a run:

  git commit --allow-empty -m "Trigger dev deploy" && git push origin dev

Watch it under the repository's Actions tab. Only ${REPO_PATH} can use this
identity, and only to start a build - stable still deploys by hand.
DONE
