# Infrastructure

What exists, where, and how it is configured. Written to be handed to someone
who did not build it.

**No credential appears in this document, and none needs to.** The application
has no login of its own: people reach it through IAP with their own Google
account, and the service reads its database password from Secret Manager with
the identity Cloud Run gives it. There is nothing to distribute.

`deploy/inventory.sh` prints the live state of everything below. Prefer it to
this file where the two disagree - a document goes stale and a query does not.

---

## Project and region

| | |
|---|---|
| Project | `emea-gcp-ema-tt-605a5-sbx-1` (number `531453292736`) |
| Region | `me-central2` (Dammam) |
| Classification | **public** - synthetic data only; nothing real belongs here |

Everything is in one region. There is no multi-region, no failover and no
high-availability configuration, and for a demonstration platform that is the
correct trade rather than an omission.

---

## The two environments

```
person --(Google sign-in via IAP)--> eaudit-app / eaudit-dev  [Cloud Run]
                                       |          |
                                       |     ollama sidecar (localhost:11434)
                                       |
                               Direct VPC egress
                                       |
                          Cloud SQL eaudit-db (private IP)
                          audit  |  audit_dev
```

| | stable | dev |
|---|---|---|
| Cloud Run service | `eaudit-app` | `eaudit-dev` |
| URL | https://eaudit-app-6enxb67xiq-wx.a.run.app | https://eaudit-dev-6enxb67xiq-wx.a.run.app |
| Git branch | `staging` | `dev` |
| Deployed by | a person, `deploy/deploy.sh stable` | every push to `dev`, automatically |
| Database | `audit` | `audit_dev` |
| Secret holding its connection string | `eaudit-database-url` | `eaudit-dev-database-url` |
| Migration job | `eaudit-migrate` | `eaudit-dev-migrate` |
| Seed job | `eaudit-seed` | `eaudit-dev-seed` |
| Max instances | 3 | 1 |
| Demo taxpayers loaded | yes | yes |
| Regulatory corpus loaded | yes | yes |

Both scale to zero when idle. One Cloud SQL **instance** serves both, with a
separate database and credential per environment - so a dev migration or seed
cannot reach the data people are looking at, while the idle bill stays at one
instance. Capacity is shared, and Cloud SQL grants its users
`cloudsqlsuperuser`, so this separates data and is not a boundary between two
people. Right for synthetic data; not right for anything real.

---

## Cloud Run service shape

One service, two containers, sharing a network namespace.

| Container | CPU | Memory | Port |
|---|---|---|---|
| `app` | 2 | 2 GiB | 8080 - the only exposed port |
| `ollama` | 4 | 10 GiB | none; reached on `localhost:11434` |

6 CPU and 12 GiB per instance while serving. The frontend is built into the
application image and served at `/` by `app/main.py`, so there is one service,
one origin and no service-to-service hop to authorise.

| | |
|---|---|
| Ingress | `all` (IAP decides who gets through) |
| Concurrency | 8 requests per instance |
| Request timeout | 3600s - an investigation round runs for minutes; at 600s one was cut off and answered 504 |
| Min / max instances | 0 / 3 (stable), 0 / 1 (dev) |
| VPC | `eaudit-net` / `eaudit-subnet`, direct egress, `all-traffic` |
| Runs as | `eaudit-run@…` - Cloud SQL client and secret accessor, nothing more |

Direct VPC egress rather than a Serverless VPC Access connector: a connector is
two always-on e2-micro instances whether or not anything uses them.

---

## Database

| | |
|---|---|
| Instance | `eaudit-db`, PostgreSQL 16 |
| Tier / edition | `db-f1-micro`, **ENTERPRISE** |
| Storage | 10 GB |
| Address | private IP only, over VPC peering |
| Backups | **none** (`--no-backup`) |
| Extensions | `vector`, `pg_trgm` - created by migration `0026` |
| Peering range | `eaudit-psa-range` (`10.60.0.0/16`, global) |

`--edition=ENTERPRISE` is load-bearing. The default is Enterprise Plus, which
rejects shared-core tiers and directs you to `db-perf-optimized-N-*` - roughly
$290/month.

Private IP because many organisations enforce
`constraints/sql.restrictPublicIp`, and because nothing here dials the database
over TCP anyway: both the service and the migration jobs reach it through the
Cloud SQL connector, which authenticates by IAM.

**Backups are off, and that is a decision to revisit before anything matters.**
The data is synthetic and regenerable by `deploy/seed.sh`; the regulatory
corpus is not, and re-ingesting it is a manual pass through the UI.

---

## Identities

| Identity | What it is for | Holds |
|---|---|---|
| `eaudit-run@…` | what the Cloud Run services run as | `cloudsql.client`, `secretmanager.secretAccessor` |
| `eaudit-deployer@…` | what GitHub Actions deploys as | `cloudbuild.builds.editor`, `serviceusage.serviceUsageConsumer`, `iam.serviceAccountViewer`, `cloudsql.viewer`, `run.viewer`, `secretmanager.viewer`, `storage.admin`, and `actAs` on the build account |
| `531453292736-compute@…` | what Cloud Build runs builds as | project Editor by default - the most privileged identity here |

The build account is where the real authority lives: it deploys services, reads
secrets and reaches the database. Anyone who can start a build in this project
can do what it can do.

---

## Deployment

| | |
|---|---|
| Image registry | Artifact Registry `eaudit` in `me-central2` |
| Application image | `eaudit-app:<commit sha>` |
| Model image | `eaudit-ollama:bge-m3-gemma3-4b` - tagged by its models, not the commit |
| Build config | `deploy/cloudbuild.sidecar.yaml` |
| Migration | a gated Cloud Run job; a failed migration fails the build, so no revision serves against a schema that did not apply |

**dev deploys itself.** A push to the `dev` branch runs
`.github/workflows/deploy-dev.yml`, which authenticates by workload identity
federation and runs the repository's own `deploy/deploy.sh dev`. **No secret is
stored in GitHub**: the workflow exchanges a short-lived GitHub token for Google
credentials, and the trust is a condition on Google's side restricted to this
one repository.

| | |
|---|---|
| Identity pool / provider | `github` / `github-oidc` (global) |
| Restricted to | `andredoubal/AI-E-Audit-Platform` |
| Set up by | `deploy/setup-github-actions.sh` |

**stable deploys by hand**, deliberately. `deploy/deploy.sh stable` refuses to
run without a terminal, so no workflow can deploy it even by mistake.

---

## Who can reach what

| Layer | Mechanism |
|---|---|
| Browser sign-in | IAP, `run.googleapis.com/iap-enabled` on both services |
| Who may sign in | `domain:deloitte.com` holding `roles/iap.httpsResourceAccessor` |
| Who may invoke | `domain:deloitte.com` holding `roles/run.invoker` |
| Who the application thinks you are | the email IAP forwards; `app/identity.py` refuses to record an action without one |

`allUsers` is refused by organisation policy, and that is a security control
rather than an obstacle - nothing here was engineered around it. Without IAP a
private Cloud Run service answers a browser with a bare `403` and the only way
in is `gcloud run services proxy`, one viewer at a time.

A deploy carries the IAP setting forward rather than re-deciding it
(`_IAP=preserve`), because `gcloud run services replace` removes what a spec
does not mention - and a deploy that silently switched off the team's sign-in
looked exactly like a healthy service.

---

## The model

Both environments run Ollama as a sidecar with two models baked into the image.

| Model | Role | Notes |
|---|---|---|
| `bge-m3` | embeddings | the regulatory corpus is bound to it and cannot be re-pointed without re-ingesting |
| `gemma3:4b` | generation | the case chat, the investigator's hypotheses, the drafting agents, the article sweep |

Generation runs on CPU: it works, and it is slow - tens of seconds for a chat
answer, minutes for an article sweep that screens every article in the corpus.
That is a deliberate trade against roughly $480 a month for an always-on GPU.
Everything deterministic - validation, reconciliation, flags, duplicate
detection, VAT arithmetic, the report - is Python and answers immediately.

Which model answers is configuration, not code: `LLM_TARGET` selects the
platform and nothing above `app/llm/` knows what it is.

---

## What costs money

| | |
|---|---|
| Cloud SQL | **~$8–12/month, always on** - the only thing that cannot scale to zero |
| Artifact Registry | under $1/month |
| Both Cloud Run services | ~$0 idle; cents per active hour |
| Cloud Build | within the free tier at this rate |

Park the database between sessions:
`gcloud sql instances patch eaudit-db --activation-policy=NEVER` (`ALWAYS` to
bring it back).

**The one setting that can empty a budget is `--min-instances` above zero.**
Budget alerts are set on the project with a forecasted threshold, which is the
alert that gives days of warning rather than telling you afterwards.

---

## What is not set up

Stated plainly, because a handover that lists only what exists is misleading.

- **No database backups.** Synthetic data is regenerable; the ingested
  regulatory corpus is not.
- **No monitoring or alerting** beyond the billing budget. Nothing pages anyone
  if a service starts failing.
- **No authentication of the application's own.** IAP is the whole of it; there
  are no roles, no per-user scoping, and anyone who can sign in can do
  everything, including sign off findings.
- **One region, no HA, no failover.**
- **The corpus is loaded by hand** through the UI, per environment. There is no
  automated ingestion.
- **`main` deploys nothing.** It is GitHub's default branch and identical to
  `staging`; anyone cloning lands on a branch that is not the one serving.

---

## Reproducing or removing all of it

`deploy/README.md` builds this from an empty project, in order, with the reason
for each decision. `deploy/teardown.sh` lists and removes every resource named
here, in dependency order, and asks before each one.
