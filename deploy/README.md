# Deploying to Cloud Run

One service and a managed database. Written for a small budget, so every default
here is the one that costs nothing while idle.

```
you --(IAP sign-in, or gcloud run services proxy)--> eaudit-app  [private]
                                                     |         |
                                                     |    ollama sidecar
                                                     |    (localhost:11434)
                                             Direct VPC egress
                                                     |
                                          Cloud SQL (private IP)
```

**One service, not two.** The application serves its own frontend: the SPA is
built into the image and mounted at `/` by `app/main.py`, and the API keeps
`/api`. An earlier arrangement had nginx in a second Cloud Run service proxying
`/api` to a backend, and it fails wherever an organisation forbids `allUsers` -
see *When `--allow-unauthenticated` silently does nothing* below. That layout was
removed rather than kept beside this one: it is correct wherever `allUsers` may
be granted, and a trap where it may not, since it deploys successfully and fails
only on `/api`. It is in git history if a permissive environment ever wants it.

`deploy/cloudbuild.sidecar.yaml` is the deployment: the application and the
model in one instance. `deploy/cloudbuild.single.yaml` is the same thing
without a model, for a deployment that only wants the deterministic engine.

## What costs money

| | |
|---|---|
| Cloud SQL, smallest tier | **~$8–12/month, always on** - the only thing that cannot scale to zero |
| Artifact Registry | under $1/month for these images |
| The application | ~$0 at demo traffic; scales to zero |
| Ollama as a CPU sidecar | ~$0 idle; a few cents per active hour |
| Ollama on an L4 GPU | **~$0.67 per active hour** |

**The one flag that can empty a budget is `--min-instances`.** Above zero on a
GPU service that is roughly $480 a month whether or not anybody uses it. Set it
before a live demonstration if a cold start is unacceptable, and set it back to
0 immediately afterwards.

Set budget alerts before deploying anything.

---

## 0 · Budget alerts, before anything else

Billing → Budgets & alerts. Scope the budget to **this project**, not the
billing account, or the alerts fire on unrelated spend and you learn to ignore
them. Thresholds at $50 and $150 on a $200 budget, and add a **forecasted**
alert at 90%: that is the one that gives days of warning when a `--min-instances`
has been left on, rather than telling you after the fact.

A budget does not cap spending. It emails you. The real cost controls are the
flags: `--min-instances 0`, direct VPC egress rather than a connector, and
stopping Cloud SQL between sessions.

## 1 · Authenticate and choose a region

```bash
gcloud auth login            # not needed in Cloud Shell
export PROJECT=<project-id> REGION=<see below>
gcloud config set project "$PROJECT"
```

Confirm Cloud Run **and** Cloud SQL are both in the region - they do not cover
an identical list:

```bash
gcloud run regions list | grep -i "$REGION"
gcloud sql tiers list --filter="region:$REGION" --format="value(tier)" | head
```

`me-central2` (Dammam) was once reported as not offering Cloud Run. It does -
verified in 2026. Check anyway: a wrong region does not fail, it quietly creates
resources somewhere else that still bill. For a sandbox holding synthetic data
the region is only latency and price; for real taxpayer data, where the data
sits is a compliance question rather than a technical one.

Check too whether your organisation restricts regions:

```bash
gcloud resource-manager org-policies describe \
  constraints/gcp.resourceLocations --project="$PROJECT" --effective
```

## 2 · Establish what you are allowed to do

Worth two minutes, because a corporate sandbox commonly withholds several of
these and each one fails at a different, confusing point:

```bash
curl -s -X POST -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  -H "Content-Type: application/json" \
  "https://cloudresourcemanager.googleapis.com/v1/projects/$PROJECT:testIamPermissions" \
  -d '{"permissions":[
    "artifactregistry.repositories.create","cloudsql.instances.create",
    "iam.serviceAccounts.create","resourcemanager.projects.setIamPolicy",
    "run.services.create","run.jobs.create","run.jobs.run",
    "secretmanager.secrets.create","compute.networks.create"
  ]}'
```

It returns only the permissions you hold. Missing ones are usually survivable:
**the Cloud Build identity often holds project Editor where the operator holds
almost nothing**, so work the operator cannot do is done from a build instead.
That is why the build creates the image repository, runs the migration and the
seed, and sets the service's IAM policy. If a step here is refused, the answer
is generally "do it from a build" rather than "ask an administrator".

## 3 · APIs, network, and the image repository

```bash
gcloud services enable run.googleapis.com sqladmin.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com \
  secretmanager.googleapis.com compute.googleapis.com \
  servicenetworking.googleapis.com
```

The image repository is created by the build (`ensure-repo`), so nothing to do
here if you lack Artifact Registry rights.

**A network, if `default` does not exist.** Many organisations disable default
network creation, and Cloud Run needs a subnet to attach to:

```bash
gcloud compute networks list        # empty? then create one

gcloud compute networks create eaudit-net --subnet-mode=custom
gcloud compute networks subnets create eaudit-subnet \
  --network=eaudit-net --region="$REGION" --range=10.20.0.0/24 \
  --enable-private-ip-google-access
```

`--enable-private-ip-google-access` is required, not optional: the service
routes all egress through the VPC, and without this the VPC cannot reach
Google's own APIs. The symptom is a service that starts and then fails
everything, which reads as a broken build rather than a routing setting.

Pass the names as `_NETWORK` and `_SUBNET` at build time if they are not
`default`.

## 4 · The database

Private IP, because many organisations enforce `constraints/sql.restrictPublicIp`
- and because nothing here dials the database over TCP anyway. Private IP needs
a peering range first:

```bash
gcloud compute addresses create eaudit-psa-range \
  --global --purpose=VPC_PEERING --addresses=10.60.0.0 --prefix-length=16 \
  --network=eaudit-net

gcloud services vpc-peerings connect \
  --service=servicenetworking.googleapis.com \
  --ranges=eaudit-psa-range --network=eaudit-net

gcloud sql instances create eaudit-db \
  --database-version=POSTGRES_16 --tier=db-f1-micro --edition=ENTERPRISE \
  --region="$REGION" --storage-size=10GB --no-backup \
  --network=eaudit-net --no-assign-ip

gcloud sql databases create audit --instance=eaudit-db
export SQL_INSTANCE="$PROJECT:$REGION:eaudit-db"
```

**`--edition=ENTERPRISE` is load-bearing.** Without it the instance defaults to
Enterprise Plus, which rejects shared-core tiers and directs you to
`db-perf-optimized-N-*` - roughly $290/month, which would consume a $200 budget
in three weeks. Do not follow that suggestion.

**`--no-assign-ip` requires `--network`.** On its own it leaves the instance
with no connectivity at all and the create is refused.

**The extensions look after themselves.** The regulatory corpus needs `vector`
and `pg_trgm`; migration `0026` issues `CREATE EXTENSION IF NOT EXISTS` for
both, and both are on Cloud SQL's allowed list.

Stop the instance between sessions to drop the idle cost to storage alone:
`gcloud sql instances patch eaudit-db --activation-policy=NEVER`.

## 5 · The connection string, as a secret

It contains the password, so it lives here and nowhere else - not in an image,
not in a deploy command, not in this file, and not in your shell history:

```bash
read -rs -p "Choose a DB password: " DB_PASS; echo
echo "length: ${#DB_PASS}"        # must be > 0

gcloud sql users create audit --instance=eaudit-db --password="$DB_PASS"

printf '%s' "postgresql+psycopg://audit:$DB_PASS@/audit?host=/cloudsql/$SQL_INSTANCE" \
  | gcloud secrets create eaudit-database-url --data-file=-
unset DB_PASS
```

Do all three in one shell session. If it reconnects between them, the variable
is gone and you write a secret with an empty password into it - which surfaces
much later as an authentication failure in the migration.

The connection string names the **Cloud SQL socket**, not the private IP. That
is correct: the application and the migration job both reach the database
through the connector, which authenticates by IAM.

If the secret already exists, add a version rather than creating it -
`gcloud secrets versions add` - so `:latest` matches the user you just set.

## 6 · Identities

```bash
# What the service runs as. Skip this and Cloud Run uses the default compute
# account, which carries project Editor: a flaw in the container would be a
# flaw in the project. This one opens the database and reads one secret.
gcloud iam service-accounts create eaudit-run --display-name="e-Audit runtime"
export RUN_SA="eaudit-run@$PROJECT.iam.gserviceaccount.com"
for role in cloudsql.client secretmanager.secretAccessor; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member "serviceAccount:$RUN_SA" --role "roles/$role" --condition=None --format=none
done
```

**Then work out what the build actually runs as, before granting it anything:**

```bash
gcloud iam service-accounts list --format="value(email)"
```

Google no longer creates `PROJECT_NUMBER@cloudbuild.gserviceaccount.com` for
newer projects. Where it is absent, builds run as
`PROJECT_NUMBER-compute@developer.gserviceaccount.com` - and granting roles to
the legacy address instead lands them on a principal that does not exist, which
surfaces as a permission error with no obvious cause.

```bash
BUILD_SA="<whichever of the two exists>"
for role in run.admin iam.serviceAccountUser cloudsql.client \
            secretmanager.secretAccessor compute.networkUser logging.logWriter; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member "serviceAccount:$BUILD_SA" --role "roles/$role" --condition=None --format=none
done
```

`logging.logWriter` matters: with `logging: CLOUD_LOGGING_ONLY` set in the build
configs, a build whose identity cannot write logs fails immediately with a
message about log storage rather than about permissions.

## 7 · Build and deploy

There are two deployments:

| | branch | service | database | who it is for |
|---|---|---|---|---|
| **stable** | `staging` | `eaudit-app` | `audit` | the link your team has |
| **dev** | `dev` | `eaudit-dev` | `audit_dev` | work, to be looked at |

Work goes to `dev`, which deploys itself. When it holds up, merge `dev` into
`staging` and run `deploy/deploy.sh stable` - that merge is the only thing that
moves what your team sees.

Same image, same region, same Cloud SQL instance, same model sidecar. A
different service, a different database and a different secret - so a dev
migration, a dev seed or a dev upload cannot reach the data people are looking
at. Both scale to zero, so the second one adds nothing to the idle bill:
Cloud SQL is billed per *instance*, and there is still one instance.

Deploy with the script, not the raw build:

```bash
deploy/deploy.sh dev        # from staging
deploy/deploy.sh stable     # from main, and it asks first
```

It resolves the project, the SQL connection name, the runtime service account
and your current branch itself, refuses to deploy stable from anything but
`staging`, prints what it is about to do, and asks before touching the deployment
people are using. Nothing comes from an exported shell variable - see the
warning below for why that matters more than it sounds.

A new environment needs its database once, before its first deploy:

```bash
deploy/new-environment.sh dev
```

That creates the database and its user on the existing instance, generates the
password, writes the connection string straight into Secret Manager, and never
prints it - so there is no password to keep in a shell that might reconnect.

Demonstration data, per environment and separately, because it writes:

```bash
deploy/seed.sh dev
```

The build itself builds both images, runs the migration as a **gated job**,
deploys, then sets the service's IAM policy. A failed migration fails the
build, so no revision ever serves against a schema that did not apply.

### Deploying on every push

```bash
deploy/auto-deploy.sh dev            # push to staging -> deploy dev
deploy/auto-deploy.sh dev --status
deploy/auto-deploy.sh dev --off
```

A Cloud Build trigger running the same config the manual script runs, so the
two cannot drift. It needs the repository connected to Cloud Build once -
**Cloud Build → Triggers → Connect Repository** in the console, which installs
the Cloud Build GitHub App and needs someone who can authorise that on GitHub.

**Where that connection cannot be made**, deploy from GitHub Actions instead:

```bash
deploy/setup-github-actions.sh
```

A repository under a *personal* GitHub account can only be linked to Cloud
Build by its owner - a collaborator cannot, no matter what the owner installs,
because the connection authenticates as whoever makes it and GitHub does not
share an app installation with collaborators. Actions runs inside the
repository, so there is nothing to link and nothing to ask for.

The script configures workload identity federation and writes the two resulting
names into `.github/workflows/deploy-dev.yml`; commit it and the push is the
first deploy. **No secret is stored anywhere.** The workflow exchanges a
short-lived GitHub token for Google credentials, and the trust is a condition on
Google's side restricted to this one repository - so there is no service-account
key to leak, and adding it needs only write access, not repository admin.

The workflow runs `deploy/deploy.sh dev`, not a copy of what it does, so an
automatic deploy and a hand-run one stay the same deploy. `stable` refuses to
run without a terminal: its confirmation cannot be answered by a machine, and a
prompt nothing can answer is a hang rather than a question.

The trigger's substitutions are frozen when it is created, so re-run the script
after changing anything in `deploy/environments.sh`.

`stable` refuses unless you pass `--i-mean-it`. A trigger cannot stop and ask,
and every push to `staging` would reach your team with nothing in between; that
is reasonable once `staging` is protected and only reached through review, and
worth saying out loud rather than inheriting.

`main` deploys nothing. It is GitHub's default branch and currently identical
to `staging`; either make `staging` the default so the branch people land on is
the one that is live, or keep merging into `main` and treat it as the record.
Leaving it stale and unmentioned is the option that misleads.

Adding a third environment is adding a block to `deploy/environments.sh`.

`deploy/INFRASTRUCTURE.md` is the inventory of what all of this produced -
every service, database, secret, identity and network, with what is *not* set
up stated as plainly as what is. `deploy/inventory.sh` prints the live state,
queried rather than remembered, and names secrets without printing their
values.

**Pass `SHORT_SHA` explicitly.** It is populated only for trigger-fired builds;
a manual `gcloud builds submit` leaves it empty, which produces an image tag
ending in a bare `:` and fails the push.

**Re-export `$REGION`, `$SQL_INSTANCE` and `$RUN_SA` in each new shell.** Cloud
Shell drops them when it reconnects, and `_REGION="$REGION"` with `$REGION`
unset does not fall back to this file's default - an empty substitution
*replaces* the default. The build's first step checks for this and stops with
the values it was given, rather than failing several steps later inside a
`gcloud` call about an attribute nobody mentioned.

**Commit before you build.** The image is tagged with the last commit, so
uncommitted edits deploy under a tag that does not describe them - and a
rollback to that tag will not reproduce them.

`deploy/cloudbuild.single.yaml` is the same deployment without a model: one
container, `LLM_TARGET=echo`, and the platform says so on every screen that
would have used one. It takes the same substitutions, so
`deploy/deploy.sh` can be pointed at it by editing one line if an environment
should run without a model. Every deterministic rule, reconciliation and report works
without a model, so it is a real option and not a broken build.

### The model, and what it costs to run on a CPU

`cloudbuild.sidecar.yaml` puts Ollama in the **same instance** as the
application, as a second container with no port. Containers in one Cloud Run
instance share a network namespace, so the application reaches the model on
`localhost` - no ingress, no IAM, no token, and none of the
`--allow-unauthenticated` trouble described below.

Two models are baked into that image, and they are two different decisions:

| | | |
|---|---|---|
| `bge-m3` | embeddings | The regulatory corpus is bound to it. Changing it strands every vector already ingested - see *The provider is configuration, not code*. |
| `gemma3:4b` | generation | The case chat, the investigator's hypotheses, the drafting agents, the article sweep. |

Generation runs on the CPU. It works, and it is slow: seconds per chat answer,
minutes for an article sweep that screens every article in the corpus. That is
the trade - a few cents an active hour against roughly **$480 a month** for an
always-on L4. `LLM_TIMEOUT_SECONDS` is set to 480 for that reason, under Cloud
Run's own request timeout, which is 3600s here so that a round of minutes is
not cut off part-way. If the wait is unacceptable, the model belongs
on a GPU service (`deploy/cloudbuild.ollama.yaml`) and nothing else changes.

**A deploy no longer turns IAP off.** `gcloud run services replace` is
declarative - it applies the spec in the file and removes anything the spec does
not mention - and IAP is a service annotation. So every code deploy used to
disable the team's sign-in, and the only symptom was a `403` on a service that
reported itself healthy. `_IAP` defaults to `preserve`: the deploy reads the
annotation off the running service and carries it through, which is right in
both directions, since a code push should neither add a sign-in nobody asked for
nor remove one an administrator put there. `_IAP=true` or `_IAP=false` force it.

### Pointing generation at a gateway

`_LLM_BASE_URL` moves generation to an OpenAI-shaped endpoint and leaves
embeddings on the sidecar:

```bash
read -rs -p 'key: ' K
printf '%s' "$K" | gcloud secrets create eaudit-llm-api-key --data-file=-
unset K
```

then deploy with `_LLM_BASE_URL=https://your-gateway`,
`_LLM_SECRET=eaudit-llm-api-key`, `_GENERATION_MODEL=<the model's id>`.

**The host only - no path.** LiteLLM appends `/chat/completions` itself, so a
URL that already ends in it 404s in a way that reads like the gateway is down.

**Embeddings deliberately do not follow.** The corpus is bound to whichever
model produced its vectors, so the deploy pins `EMBEDDING_*` back at the
sidecar. Left to follow `LLM_TARGET`, every vector already stored becomes
unreachable by the model now asked to search it - and retrieval returns nothing
while appearing to work. Moving embeddings is a separate decision that costs a
re-ingestion of the whole corpus.

**This is also the HUMAIN path.** `LLM_TARGET=humain` with `HUMAIN_BASE_URL` and
`HUMAIN_MODEL` is the same wire protocol under a different name, so a platform
change stays a configuration change - which is the whole reason `app/llm/`
exists as a layer.

### Where embeddings come from, and whether there is a sidecar at all

`_EMBEDDING_BASE_URL` is the second half of the same question. The sidecar
exists only if something is still served locally:

| generation | embeddings | instance |
|---|---|---|
| sidecar | sidecar | app + ollama, 6 CPU / 12 GiB |
| gateway | sidecar | app + ollama, 6 CPU / 12 GiB |
| gateway | gateway | **app alone, 2 CPU / 2 GiB** |

With nothing local the model image is not built either, which is most of the
build's wall-clock - the weights are gigabytes and a fresh worker has no cache.
A deploy drops from 15–25 minutes to about five, and the cold start stops
including a minute of loading weights.

Point both at the same host and no second block is emitted: embeddings follow
the generation target by design, so there is one endpoint and one credential.
Point them somewhere else and `_EMBEDDING_SECRET` gives that host its own.

**Changing the embedding model means re-ingesting the corpus.** Vectors do not
convert - they stop being readable by the model now asked to search them, and
retrieval returns nothing while every health check stays green. Delete the
document versions and load them again.

`_EMBEDDING_DIMENSIONS` asks the platform for a shorter vector where it
supports one - worth setting, because pgvector's approximate indexes stop at
2000 dimensions and a corpus embedded above that can never be given one without
embedding it again.

**Whether it can be used depends on the client, not only the platform.** LiteLLM
decides which parameters an embedding model accepts by matching its *name*
against OpenAI's models. A gateway serving something else under the same
protocol is unrecognised, and the call is refused before it is sent:

```
UnsupportedParamsError: Setting dimensions is not supported for
OpenAI `text-embedding-3` and later models.
```

That is not the gateway's answer - ours honours the parameter at 768, 1536 and
3072. It is a client-side guess about a model it has never heard of. The
adapter sets `drop_params = False` deliberately, so this raises rather than
silently sending the call without the parameter and storing vectors at a width
nobody chose. Leave it blank against such a gateway and take the model's
default.

### The trap: a service on the VPC cannot reach the internet

`--vpc-egress all-traffic` sends **every** outbound packet through `eaudit-net`,
and that network has no Cloud NAT. Nothing on the internet is reachable from
the service.

This is invisible while the only destinations are `localhost` and Cloud SQL's
private IP - which is the whole of the sidecar arrangement. It appears the
moment anything points at a hosted API, and it appears badly: every call hangs
until Cloud Run returns **504**, and the only clue in the log is a LiteLLM
warning about failing to fetch a *cost map*. Nothing mentions the gateway,
nothing mentions the model, and the obvious conclusion - that the model is
broken - is wrong.

So egress is chosen from where the models are rather than fixed:

| generation and embeddings | egress |
|---|---|
| both local | `all-traffic` |
| either remote | `private-ranges-only` |

`private-ranges-only` keeps RFC1918 on the VPC, which is what the Cloud SQL
connector needs, and lets everything else go straight out. `_VPC_EGRESS`
overrides it - set `all-traffic` where a Cloud Router and Cloud NAT keep every
packet inside the VPC for inspection, which costs about $33/month plus data.

`_CAPABILITIES` is what the operator declares the generation model can do, and
it is a declaration rather than an interrogation: an agent that needs something
undeclared fails **by name** instead of grinding against a model that cannot
serve it. Remove `json_output` and every generative feature reports itself
unavailable, which is how this deployment ran before generation was added.

The instance is 6 CPU and 12 GiB while it is serving - 2/2Gi for the
application, 4/10Gi for the model, which holds about 4.5 GB of weights resident
for the instance's life. It still scales to zero.

### Redeploying

The same command. Steps 1–6 are one-time. The model image is **not** rebuilt
unless the model list changes - it is tagged by the models it holds
(`bge-m3-gemma3-4b`), not by the commit, so a rebuild that pulls the same
weights costs nothing to push.

Rollback names a build, because images are tagged with the commit:

```bash
gcloud run deploy eaudit-app --region "$REGION" \
  --image "$REGION-docker.pkg.dev/$PROJECT/eaudit/eaudit-app:<older-sha>"
```

## 8 · Look at it

Nothing is on the internet, by design:

```bash
gcloud run services proxy eaudit-app --region "$REGION" --port 8080
# then http://localhost:8080, or Cloud Shell's Web Preview on port 8080
```

The proxy is a **foreground process**. It dies when you Ctrl+C it, run something
else in that tab, or let Cloud Shell reconnect - and everything then fails in
ways that look like authentication problems. Run it detached if you would rather
not think about it:

```bash
nohup gcloud run services proxy eaudit-app --region "$REGION" --port 8080 \
  > ~/proxy.log 2>&1 &
```

## 9 · Demo data

```bash
# Ten illustrative taxpayers, as a build - creating and running a Cloud Run job
# needs permissions an operator may not hold, and the build identity does.
gcloud builds submit --config deploy/cloudbuild.seed.yaml \
  --substitutions=SHORT_SHA="$(git rev-parse --short HEAD)",_REGION="$REGION",\
_SQL_INSTANCE="$SQL_INSTANCE",_RUN_SA="$RUN_SA",_NETWORK=eaudit-net,_SUBNET=eaudit-subnet

# A complete two-round investigation in one case. Drives the API, not the
# database, so it runs against the proxy rather than as a job.
pip3 install --user openpyxl
python3 -m app.demo.seed_investigation --api http://127.0.0.1:8080/api
```

The second is the one worth running: it uploads registers with planted defects,
runs two rounds, raises and answers an evidence request, and leaves a case with
findings to look at. Without it every case opens on "Attach any Excel workbooks
to begin".

---

## When `--allow-unauthenticated` silently does nothing

The failure that cost the most time, and the reason this deploys as one service.

`--allow-unauthenticated` works by granting `allUsers` the invoker role. Where an
organisation enforces domain-restricted sharing
(`constraints/iam.allowedPolicyMemberDomains`), that grant is **refused - and the
deploy still reports success**. The service is left silently requiring a
credential.

With two services that is fatal: nginx must call the backend and has no identity
to present. The app loads normally, because nginx serves it directly, and every
`/api` call answers 401. A deploy that succeeded, an app that looks fine, one
path broken.

Check for it directly - an empty policy is the symptom:

```bash
gcloud run services get-iam-policy eaudit-app --region "$REGION"
```

One service removes the problem: there is no second service to authenticate to.
`_INVOKER` then grants a domain (or `allUsers` where permitted) the invoker role
from inside the build, which also works where the operator lacks
`run.services.setIamPolicy`.

## Who can see it

**Cloud Run has no browser sign-in.** A private service returns 403 to a browser
with no login page - for you as much as for anyone else. Granting a domain
`roles/run.invoker` means "may call with a token", not "may open in Chrome".

| | How someone views it | Cost |
|---|---|---|
| `allUsers` permitted | Open the URL | zero |
| Otherwise | `gcloud run services proxy` + Web Preview, per person | zero |
| A real URL with a sign-in page | IAP behind an HTTPS load balancer | ~$18/month, ~1 hour |

For the middle row, each viewer needs **two** roles - `run.invoker` to call it
and `run.viewer` for `proxy` to look it up:

```bash
for role in run.invoker run.viewer; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="domain:example.com" --role="roles/$role" --condition=None --format=none
done
```

Nothing needs starting: Cloud Run scales to zero and cold-starts on demand, and
each viewer's proxy is their own. Only Cloud SQL must be running.

## The application authorises nobody, and attributes everything

There is no login, no user model and no per-user scoping: anyone who can reach
the service can create cases, upload registers and read findings.

Sign-offs are a separate matter. `app/identity.py` takes the actor's name from an
identity header and **refuses the action** when there is none, rather than
recording it against a placeholder - the same principle as `NOT_RUN` in the rules
engine. Only IAP sets that header; Cloud Run's IAM authenticates the caller but
tells the application nothing about them.

So without IAP, every write is refused until `_DEV_ACTOR` is set - and setting it
stamps **every** sign-off with one name. That is honest while the data is
synthetic and dishonest the moment it is not. Put IAP in front before anything
real, and leave `_DEV_ACTOR` blank.

The corpora are also unsigned: `app/corpus/expenditure.yaml` and `treatment.yaml`
carry an empty `reviewed_by`, and every finding resting on them says so. Findings
from this deployment are demonstrations, not assessments, until a tax specialist
signs them.

## Direct VPC egress, never a connector

A Serverless VPC Access connector provisions Compute Engine instances that bill
around the clock - a default one starts near $14/month and cannot scale to zero,
which defeats every other cost decision here. Direct egress charges for traffic
only.

`--vpc-egress all-traffic`, not `private-ranges-only`: a Cloud Run service's
address is public even when its ingress is internal, so `private-ranges-only`
sends those calls out of the VPC where they are refused. This is why Private
Google Access must be on for the subnet.

## The provider is configuration, not code

Nothing above `app/llm/` knows which model answers:

```
LLM_TARGET=openai_compatible   any host speaking the OpenAI protocol
LLM_TARGET=anthropic           Claude, through Anthropic's own API
LLM_TARGET=humain              the platform adapter
LLM_TARGET=echo                the offline stand-in (default)
```

If you point generation at a hosted API rather than an in-project model, note
that `--vpc-egress all-traffic` routes outbound calls through the VPC, which then
needs Cloud NAT to reach the public internet - and Cloud NAT bills continuously.
An in-project model needs none.

Before changing the embedding model: a corpus is bound to whichever model
produced its vectors and cannot be re-pointed without re-ingesting. Vectors from
two models are not comparable and mixing them raises nothing - retrieval simply
returns different passages, with scores that look exactly as convincing.

## When you are finished

```bash
./deploy/teardown.sh              # lists what exists
./deploy/teardown.sh --delete     # deletes it, after you type the project id
```

It deletes in dependency order, reports anything already gone as gone rather
than as an error, and names the SQL instance as holding all case data - the one
deletion that destroys something rather than something rebuildable.

It leaves the enabled APIs alone, which cost nothing, and the project-level IAM
bindings, which may be in use by something else.

To stop the bill without losing the data, stop the database rather than deleting
it: `gcloud sql instances patch eaudit-db --activation-policy=NEVER`.
