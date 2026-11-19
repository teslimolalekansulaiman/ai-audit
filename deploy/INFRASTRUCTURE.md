# Infrastructure

What this deployment is made of, what creates each piece, and what is left for
a person to do.

Everything here lives in one GCP project in one region. Generation and
embeddings are served from a container inside the Cloud Run instance, so
nothing a case contains leaves the project.

## What exists

| | Specification | Created by |
|---|---|---|
| **Cloud Run service** | one service, two containers: `app` 4 CPU / 12 GiB on port 8080, `ollama` 4 CPU / 10 GiB on localhost. Instance total **8 CPU / 22 GiB**. Require authentication, concurrency 8, timeout 3600s, min 0 / max 3, direct VPC egress `all-traffic`, Cloud SQL attached | `deploy.sh` |
| **Cloud SQL** | PostgreSQL 16, `db-f1-micro`, 10 GB, Enterprise edition, private IP only, no backups | instance by `bootstrap.sh`, database and user by `new-environment.sh` |
| **Secret Manager** | one secret: the database connection string | `new-environment.sh` |
| **VPC network and subnet** | custom mode, one subnet at `10.20.0.0/24`, private Google access **on** | `bootstrap.sh` |
| **PSA peering range** | `10.60.0.0/16`, peered to service networking | `bootstrap.sh` |
| **Artifact Registry** | one Docker repository, both images | `deploy.sh` |
| **Cloud Build** | runs the deploy, plus a gated Cloud Run migration job | `deploy.sh` |
| **IAP** | Google sign-in in front of the service | turned on by `deploy.sh`; **the grants are manual** |

### Service accounts

| | Roles | Created by |
|---|---|---|
| `eaudit-run@…` — what the service and the migration job run as | `cloudsql.client`, `secretmanager.secretAccessor` | `bootstrap.sh` |
| the project's Cloud Build account | `run.admin`, `iam.serviceAccountUser`, `cloudsql.client`, `secretmanager.secretAccessor`, `compute.networkUser`, `logging.logWriter` | granted by `bootstrap.sh` |

The build account's address depends on the project's age: newer projects have
no `PROJECT_NUMBER@cloudbuild` address and build as the compute default
instead. `bootstrap.sh` discovers which exists rather than assuming.

**The runtime account is the one that fails quietly.** Where it is absent the
deploy warns and continues, and the service comes up running as the default
compute account, which carries project Editor.

## Deploying

```bash
gcloud config set project <PROJECT_ID>    # the scripts read the project from here
export REGION=<region>                    # only if not the default

deploy/bootstrap.sh                       # once per project
deploy/new-environment.sh uat             # once per environment
deploy/deploy.sh uat --member domain:example.com    # every time
```

`--member` says who may reach the service, and granting it here is what makes
the URL the deploy prints usable straight away. It takes a GCP principal:
`domain:example.com` for everyone in an organisation, `group:team@example.com`
for a Google Group, `user:someone@example.com` for one person. A group is the
tighter choice where only part of an organisation should see taxpayer data.

Leave it out and the deploy still succeeds, but IAP is on and nobody is
granted, so the URL answers 403 to everyone. Reach it then with
`gcloud run services proxy eaudit-uat --region "$REGION"`, or grant access
afterwards with the commands below.

Run them from the root of a checkout of this branch, on any machine with
`gcloud` authenticated. Cloud Shell is the simplest: `gcloud` is already there
and already signed in.

Each step checks before it creates, so re-running any of them is safe and is
the normal way to finish a run that stopped half way.

### How long it takes

| | |
|---|---|
| `bootstrap.sh` | a few minutes, almost all of it the Cloud SQL instance |
| `new-environment.sh` | seconds |
| `deploy.sh` | **about 15 minutes** |

The deploy is dominated by one thing: the build pulls the Ollama base image and
then `ollama pull`s each model in `SIDECAR_MODELS`, baking the weights into a
layer. That is deliberate — the service scales to zero, and a model pulled at
container start would be re-downloaded on every scale-from-zero, on a
deployment whose point is not paying for idle.

**It does this on every deploy, not only the first.** The build worker is fresh
each time and holds no layer cache, so the weights are fetched again even when
the resulting image is identical. The push is then cheap, because the layers
already exist in the registry — but the pull is not, and it is most of the wall
clock. A build that checked whether the tag already existed could skip it; none
does today.

## Granting access afterwards

Only needed if the deploy was run without `--member`:

```bash
for role in iap.httpsResourceAccessor run.invoker; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="domain:example.com" --role="roles/$role" --condition=None
done
```

Until that is granted, `gcloud run services proxy` reaches the service one
viewer at a time.

With `--member` on the deploy, there is no manual step: every resource in this
document is created by one of the three scripts.

## Removing it again

Everything this branch deploys is named for its environment, so it comes out by
name and nothing shared goes with it:

```bash
gcloud run services delete eaudit-uat         --region "$REGION"
gcloud run jobs     delete eaudit-uat-migrate --region "$REGION"
gcloud run jobs     delete eaudit-uat-seed    --region "$REGION"
gcloud secrets      delete eaudit-uat-database-url
gcloud sql databases delete audit_uat --instance=eaudit-db
gcloud sql users     delete audit_uat --instance=eaudit-db
```

The network, the Cloud SQL instance, the service accounts and Artifact Registry
are left alone, because anything else in the project may be using them.

### What is this environment's, and what is shared

Worth reading before running the deletions in a project that holds more than
one environment:

| | This environment's | Shared |
|---|---|---|
| Cloud Run service | `eaudit-uat` | |
| Jobs | `eaudit-uat-migrate`, `eaudit-uat-seed` | |
| Secret | `eaudit-uat-database-url` | |
| Database and user | `audit_uat` | the Cloud SQL **instance** holding it |
| Application image | `eaudit/eaudit-uat:<sha>` | the Artifact Registry repository |
| Sidecar image | `eaudit-ollama:<model list>` | the repository, and the tag itself |
| Network, subnet, peering range | | all shared |
| Runtime and build service accounts | | shared |

The sidecar image is the one to think about. Its name is fixed and its **tag is
the model list** — `bge-m3 gemma3:4b` becomes `bge-m3-gemma3-4b` — so two
environments asking for the same models share one image deliberately, and two
asking for different models cannot collide. Which means deleting it is safe
only while nothing else is on those same models.

The images are not removed by the deletions above. They cost only storage, but
the sidecar's is gigabytes:

```bash
gcloud artifacts docker images delete \
  "$REGION-docker.pkg.dev/$PROJECT/eaudit/eaudit-uat" --delete-tags
gcloud artifacts docker images delete \
  "$REGION-docker.pkg.dev/$PROJECT/eaudit/eaudit-ollama:bge-m3-gemma3-4b"
```

**The sharpest edge here is a typo.** `gcloud sql databases delete audit_uat`
with the suffix dropped deletes `audit`, which is a different environment's
database and is not recoverable. Paste these rather than typing them.

**`deploy/teardown.sh` is a different thing and is not this.** It removes the
whole deployment — every service it knows of, the Cloud SQL *instance* with
every database on it, both service accounts, the network. Use it to empty a
project, never to undo one environment.

## Configuration is a file, not a console

Environment variables are never set on the service by hand. They live in
`deploy/environments.sh`; the deploy renders them into the service
declaratively, so a setting the spec does not mention is **removed**, and an
edit made in the console is undone by the next deploy. To change a model, a
limit or the sidecar's memory, edit that file and run the same deploy command.

## Two things that will bite

**The VPC has no Cloud NAT.** With no remote model, egress is `all-traffic` and
every packet goes through the VPC — which is what makes this deployment
self-contained, and also means the service can reach nothing on the public
internet. Point anything at a remote endpoint later and it needs either
`VPC_EGRESS=private-ranges-only` or a Cloud NAT on the network.

**Private Google access is not optional.** Without it on the subnet, the VPC
cannot reach Google's own APIs. The symptom is a service that starts and then
fails everything, which reads as a broken build rather than a routing setting.
