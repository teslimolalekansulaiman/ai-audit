# Deploying to Cloud Run

Three services, a managed database and a corpus. Written for a small budget, so
every default here is the one that costs nothing while idle.

```
you --(authenticated tunnel)--> frontend  [private, nginx]
                                    |
              Direct VPC egress, /api proxied to
                                    v
                                 backend   [ingress internal]
                                    |
                         +----------+----------+
                         v                     v
                   Cloud SQL socket      ollama [ingress internal]
                   (pgvector, pg_trgm)
```

The frontend proxies `/api` to the backend, so the browser only ever talks to
one origin and no CORS is involved. That is why `API_UPSTREAM` is set at
container start rather than compiled in: Vite resolves `import.meta.env` when it
builds, so a baked-in address would need a rebuild per environment.

## What costs money

| | |
|---|---|
| Cloud SQL, smallest tier | **~$8-12/month, always on** - the only thing that cannot scale to zero |
| Artifact Registry | under $1/month for these images |
| Backend and frontend | ~$0 at demo traffic; both scale to zero |
| Ollama on CPU | ~$0 idle; a few cents per active hour |
| Ollama on an L4 GPU | **~$0.67 per active hour** |

**The one flag that can empty a budget is `--min-instances`.** Set it above zero
on the GPU service and you are paying roughly $480 a month whether or not anyone
is using it. Raise it immediately before a live demonstration; lower it
immediately afterwards.

Set budget alerts before deploying anything.

---

## 0 · Budget alerts, before anything else

Billing → Budgets & alerts → thresholds at $50 and $150. Cloud Run's per-second
billing is safe; a forgotten `--min-instances` is not.

## 1 · Authenticate and choose a region

```bash
gcloud auth login
export PROJECT=<project-id> REGION=<see below>
gcloud config set project "$PROJECT"
```

Confirm Cloud Run **and** Cloud SQL are both in the region - they do not cover
an identical list:

```bash
gcloud run regions list
gcloud sql tiers list --filter="region:$REGION" --format="value(tier)" | head
```

`me-central2` (Dammam) has been reported as not offering Cloud Run. For a
sandbox holding synthetic data the region is only latency and price; for real
taxpayer data, where the data sits is a compliance question rather than a
technical one.

## 2 · Enable APIs and create the image repository

```bash
gcloud services enable run.googleapis.com sqladmin.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com

gcloud artifacts repositories create eaudit \
  --repository-format=docker --location="$REGION"
```

Then turn on Private Google Access for the subnet the services will use. The
deployment routes all outbound traffic through the VPC (see *How the three
services reach each other*), and without this the VPC cannot reach Google's own
APIs once that is on:

```bash
gcloud compute networks subnets update default \
  --region="$REGION" --enable-private-ip-google-access
```

If you use a network other than `default`, name it in `_NETWORK` and `_SUBNET`
when you submit the build, and enable the flag on that subnet instead.

## 3 · Create the database

```bash
gcloud sql instances create eaudit-db \
  --database-version=POSTGRES_16 --tier=db-f1-micro \
  --region="$REGION" --storage-size=10GB --no-backup \
  --no-assign-ip

gcloud sql databases create audit --instance=eaudit-db
gcloud sql users create audit --instance=eaudit-db --password='<choose one>'

export SQL_INSTANCE="$PROJECT:$REGION:eaudit-db"
```

**`--no-assign-ip` because nothing dials the database over TCP.** The
application reaches it through the Cloud SQL socket, and the migration job the
same way. Without the flag the instance is given a public address that no part
of this deployment uses, and its authorized-network list is then the only thing
between the internet and a password.

**The extensions look after themselves.** The regulatory corpus needs `vector`
and `pg_trgm`, and migration `0026` issues `CREATE EXTENSION IF NOT EXISTS` for
both. Both are on Cloud SQL's allowed list, so the migration step creates them
and there is nothing to do here.

Worth knowing for local work, though: Homebrew builds pgvector for PostgreSQL 17
and 18 only, so a local `postgresql@16` cannot run this repository's full test
suite. Point `TEST_DATABASE_URL` at a pgvector-capable server.

Stop the instance between sessions to drop the idle cost to storage alone:
`gcloud sql instances patch eaudit-db --activation-policy=NEVER`.

## 4 · Put the connection string in Secret Manager

It contains the password, so it lives here and nowhere else.

```bash
printf '%s' "postgresql+psycopg://audit:<password>@/audit?host=/cloudsql/$SQL_INSTANCE" \
  | gcloud secrets create eaudit-database-url --data-file=-
```

## 5 · Create the identity the services run as

Skip this and Cloud Run uses the default compute account, which carries project
**Editor**: a flaw in the container would be a flaw in the project. This one can
open the database and read one secret, and that is all it can do.

```bash
gcloud iam service-accounts create eaudit-run \
  --display-name="e-Audit runtime"

RUN_SA="eaudit-run@$PROJECT.iam.gserviceaccount.com"

for role in cloudsql.client secretmanager.secretAccessor; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member "serviceAccount:$RUN_SA" --role "roles/$role" --condition=None
done

export RUN_SA
```

Pass it as `_RUN_SA` in steps 7 and 8. Left blank the builds still run — they
deploy on the default account and say nothing — so set it before anything holds
data you care about.

## 6 · Grant Cloud Build what it needs

```bash
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
SA="$PROJECT_NUMBER@cloudbuild.gserviceaccount.com"

for role in run.admin iam.serviceAccountUser cloudsql.client \
            secretmanager.secretAccessor compute.networkUser; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member "serviceAccount:$SA" --role "roles/$role" --condition=None
done
```

## 7 · Build the model service

CPU first, embeddings only. This takes a while - it bakes a 1.2 GB model into
the image.

```bash
gcloud builds submit --config deploy/cloudbuild.ollama.yaml \
  --substitutions=_REGION="$REGION",_RUN_SA="$RUN_SA"

export OLLAMA_URL="$(gcloud run services describe eaudit-ollama \
  --region "$REGION" --format 'value(status.url)')/v1"
```

**Why embeddings first.** The corpus is bound to whichever model produced its
vectors and cannot be re-pointed without re-ingesting, so the embedding model is
a commitment rather than a setting - decide it once, before ingesting. Generation
is the demanding half: the article sweep declares `Capability.JSON_OUTPUT` and
screens every article in the corpus, which on CPU is slow enough to be unusable.
Add it later, on a GPU service, for as long as a demonstration lasts.

Deploy it internal-only. It has no authentication of its own, and the
application sends an `Authorization: Bearer` header carrying an API key, which
would collide with the identity token Cloud Run IAM expects in the same header.

## 8 · Build and deploy the application

```bash
gcloud builds submit --config cloudbuild.yaml \
  --substitutions=_REGION="$REGION",_SQL_INSTANCE="$SQL_INSTANCE",\
_OLLAMA_URL="$OLLAMA_URL",_RUN_SA="$RUN_SA"
```

Build, migrate, deploy. The migration runs as a gated job against the live
database before any new revision serves traffic, so a revision never starts
against a schema that did not apply - and a failed migration fails the build.

## 9 · Ingest the regulatory corpus

**A separate, deliberate act**, and the one step no build should repeat: it
embeds the whole instrument, and re-running it re-embeds a corpus that has not
changed.

```bash
gcloud run services proxy eaudit-backend --region "$REGION" --port 8000 &
curl -X POST http://localhost:8000/api/regulations/ingest \
  -F "file=@docs/<the instrument>.pdf"
```

Check what the extraction made of it before relying on retrieval - the
`/regulations` surface exists to show that rather than leave it assumed.

## 10 · Look at it

Nothing is on the internet, by design.

```bash
gcloud run services proxy eaudit-frontend --region "$REGION" --port 8080
# open http://localhost:8080
```

Making it public is a separate, deliberate act, and it publishes an
unauthenticated API - see the last section:

```bash
gcloud run services add-iam-policy-binding eaudit-frontend \
  --region "$REGION" --member allUsers --role roles/run.invoker
```

## 11 · Optional: demo data

```bash
BACKEND_IMAGE="$REGION-docker.pkg.dev/$PROJECT/eaudit/eaudit-backend:$(git rev-parse --short HEAD)"

gcloud run jobs deploy eaudit-seed --image "$BACKEND_IMAGE" --region "$REGION" \
  --set-cloudsql-instances "$SQL_INSTANCE" \
  --set-secrets "DATABASE_URL=eaudit-database-url:latest" \
  --set-env-vars SEED_DEMO_DATA=1 \
  --service-account "$RUN_SA" \
  --command /usr/local/bin/docker-entrypoint.sh --args true
gcloud run jobs execute eaudit-seed --region "$REGION" --wait
```

## 12 · After the first deployment works: build on push

Not before. A trigger cannot be fully configured until the first run exists -
`_OLLAMA_URL` does not exist until step 7 has deployed the model service, and
`_SQL_INSTANCE` and `_RUN_SA` come out of steps 3 and 5. More to the point, the
first build is where things break: a wrong region, an API nobody enabled, a
quota, an image that has never been built anywhere. Running step 8 by hand puts
that log in your terminal and lets you fix and re-run without touching git,
where a trigger would queue failed builds against every push.

There is one failure worth knowing about before automating: the build migrates
the database *before* it deploys. A run that dies in between leaves the schema
ahead of the image that is serving it. By hand you see that happen; on a trigger
you find out from the application.

Once step 8 has succeeded end to end:

```bash
gcloud builds triggers create github \
  --name=eaudit-staging \
  --repo-name=AI-E-Audit-Platform --repo-owner=andredoubal \
  --branch-pattern='^staging$' \
  --build-config=cloudbuild.yaml \
  --substitutions=_REGION="$REGION",_SQL_INSTANCE="$SQL_INSTANCE",\
_RUN_SA="$RUN_SA",_OLLAMA_URL="$OLLAMA_URL"
```

The Cloud Build GitHub App has to be connected to the repository first, which is
a one-time authorisation in the console under *Cloud Build → Triggers → Connect
repository*. There is no CLI path for granting it; the rest is the command
above.

Every push to `staging` then builds, migrates and deploys. Which is the point,
and also the reason to keep the branch deliberate: it is now a deployment, not a
place to put work in progress.

---

## How the three services reach each other

**Direct VPC egress, never a connector.** A Serverless VPC Access connector
provisions Compute Engine instances that bill around the clock - a default one
starts near $14 a month and cannot scale to zero, which would defeat every other
cost decision here. Direct egress charges for traffic only.

**`--ingress internal --allow-unauthenticated` is not a contradiction.** Ingress
decides where traffic may come from; the IAM flag decides whether a caller must
present a token. Only the project's network reaches the backend and the model
service, and callers inside it need no token - which matters because the caller
is nginx, and nginx cannot mint a Google identity token.

**All traffic, not private ranges only.** Internal ingress admits a caller on the
strength of the request having crossed the VPC, not on who sent it. Both calls
here are made to `*.run.app` names, which resolve to public Google addresses and
are therefore not private ranges: under `--vpc-egress private-ranges-only` they
would leave by the public path, arrive from outside the network, and be refused.
The frontend failure is the visible one - nginx never reaches the backend and the
app serves a blank shell - and it looks like a broken build rather than a routing
setting. `all-traffic` is why Private Google Access is enabled in step 2; with
direct egress it adds no charge, and nothing in the application calls the public
internet once the model runs in-project, so no Cloud NAT is needed.

## The provider is configuration, not code

Nothing above `app/llm/` knows which model answers. Ollama today, and a HUMAIN
endpoint later, are the same change:

```
LLM_TARGET=openai_compatible   any host speaking the OpenAI protocol
LLM_TARGET=humain              HUMAIN's own contract, four mapping functions
LLM_TARGET=anthropic           the worked example of a native adapter
```

The Anthropic SDK is an optional dependency and is not installed unless that
target is selected, so leaving the adapter in place costs nothing.

Embeddings are selected separately from generation, because the corpus is bound
to its embedding model and the reasoning model is not. That split is what makes
"keep embeddings where they are, move generation" expressible.

## The application authorises nobody, and attributes everything

There is no login, no user model and no per-user scoping: anyone who can reach
the backend can create cases, upload registers and read findings. That is a
property of the application, not of this deployment, and it is worth stating
plainly before a URL exists.

For a sandbox holding nothing real, the cheapest honest answer is to deploy both
services `--no-allow-unauthenticated` and reach them through
`gcloud run services proxy`. Making them public is a decision to accept an open
API, and should be made deliberately rather than by leaving a flag at its
default.

**Attribution is separate, and it is enforced.** Every sign-off in this system
names a person - the reviewer on a submission, the approver on a report, the
actor on a timeline entry - and that name is a claim somebody took
responsibility for a judgement they may have to defend to the taxpayer. It is
taken from the identity the platform verified, arriving as
`X-Goog-Authenticated-User-Email` from the proxy, and the request body is not
consulted. A request that carries no verified identity is refused rather than
recorded against a placeholder.

So there is one thing not to do: **never set `DEV_ACTOR` on a deployed service.**
It exists for development machines, where nothing authenticates anybody. It
cannot displace a real caller - it is read only when no identity header arrived -
but it decides what happens to a request that turns up without one, and a
placeholder there outlives everyone's memory of setting it. Left empty, such a
request is refused, which is the default and the correct answer.
