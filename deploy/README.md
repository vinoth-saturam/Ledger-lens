# Deploying ShelfGuard on Azure

Terraform for the web app (`frontend/` + `service/`) in the existing resource group
`rg-hack-ledger-lens` (subscription *agentic ai apps demo 2*, eastus). We hold **Contributor** on
that group only, so the code never creates a resource group, registers a provider or assigns a role.

## What gets built

```
browser ──https──► Container App "shelfguard-web" ──► PostgreSQL Flexible Server
                    │   (FastAPI + React, 1 replica)     ├─ shelfguard_app        (users, runs, cases, ledger)
                    │                                    └─ shelfguard_warehouse  (raw/clean/KPI tables)
                    ├──bolt──► Container App "shelfguard-neo4j" (private, knowledge graph)
                    ├──────► Azure OpenAI deployment gpt-6.2-sol on the existing account "ledger-lens"
                    └──────► Azure Files: outbox/ and runs/ (survive restarts)
Container Registry holds the image; Log Analytics (existing) holds the logs.
```

| Terraform module | Creates | Why |
|---|---|---|
| `modules/registry` | Container Registry (Basic, admin login) | Holds the image. Admin login because Contributor cannot grant AcrPull |
| `modules/storage` | Storage account + Azure Files shares `outbox`, `runs` (`neo4j` if persistent) | Dispute packs and run records outlive the container |
| `modules/database` | PostgreSQL 16 (in centralus: eastus and eastus2 reject the server size for this subscription) Flexible Server, two databases, firewall | App and warehouse stores |
| `modules/platform` | Container Apps environment, linked to Log Analytics, shares attached | Where the apps run |
| `modules/graph` | Neo4j 5 container app, TCP ingress, internal only | Knowledge graph (optional, `enable_neo4j`) |
| `modules/web_app` | The web container app, HTTPS ingress, secrets, probes | The application |
| root `main.tf` | Random names and passwords, reads existing Log Analytics and the model account, builds the image with `az acr build` | Wires it together |

Reused, not created: Log Analytics `log-ledger-lens-…`, the Foundry account `ledger-lens` (its key
is read by Terraform, so you never copy it) and its deployment `gpt-6.2-sol`.

## Deploy

```bash
az login
cd deploy/terraform
cp terraform.tfvars.example terraform.tfvars     # set admin_email
cd ../.. && bash deploy/scripts/deploy.sh        # init, plan, ask, apply, smoke test
```

The first run takes 15 to 25 minutes (PostgreSQL is slowest, then the image build). A later run
rebuilds the image only when the source or the commit changed.

| `deploy.sh` option | Effect |
|---|---|
| `--yes` | Apply without asking |
| `--require-clean` | Refuse to deploy uncommitted changes (use this for the demo build) |
| `--verify` | After the basic smoke test, run a dry-run test run and check the scored properties |

Every image is stamped with the commit it was built from: an image label, an extra tag
`git-<commit>`, and the `DEPLOYED_COMMIT` setting. A tree with uncommitted changes is marked
`-dirty`. `deploy.sh` also says when HEAD is not the `final` tag.

| After deploying | Command |
|---|---|
| URL | `terraform -chdir=deploy/terraform output -raw app_url` |
| Admin password | `terraform -chdir=deploy/terraform output -raw admin_password` |
| Logs | `az containerapp logs show -g rg-hack-ledger-lens -n shelfguard-web --follow` |
| Which commit is live | `terraform -chdir=deploy/terraform output -raw deployed_commit` |
| Check it works | `bash deploy/scripts/smoke_test.sh` (about 10 s) |
| Check it gives the scored result | `bash deploy/scripts/smoke_test.sh --run` (minutes; uses the model) |
| List images, roll back | `bash deploy/scripts/rollback.sh`, then `bash deploy/scripts/rollback.sh <tag>` |
| Remove everything | `bash deploy/scripts/destroy.sh` |

### What the checks cover

| Check | What it proves |
|---|---|
| Basic smoke test | Waits until the new revision is the only active one (Azure keeps the old one serving until the new one is healthy, and shuts it down after), then: `/api/health` is 200, the front end is served, the admin can sign in, the warehouse and Neo4j are connected |
| `--run` | A dry-run test run finishes with every step ok, has a finding for every deduction, files no valid deduction, every auto filing cites evidence, and at least 72 deductions (60% of the 120 planted) are auto-filed. The 72 floor is for the seed-42 data in the image. A test run never files anything. It reports the model calls and cost; the price is a placeholder until `model_price_per_mtok` is set |
| CI (`deploy-files` job) | Terraform format and validate, `shellcheck` and `bash -n` on the scripts, the smoke test compiles. No Azure login, nothing is created |

### Rolling back

`rollback.sh` with no argument lists the images in the registry, newest first. With a tag
(either the source-hash tag or `git-<commit>`) it deploys that existing image: nothing is rebuilt,
and the smoke test runs afterwards. The next normal `deploy.sh` moves forward again to the
current source, and rebuilds the image once. Database migrations are not undone, so before rolling back across a
migration (see `service/migrations/versions/`), check that the older image still works with the
current schema.

## What goes into the image

`.dockerignore` is an allowlist: the application code, the docs the assistant reads, and the
data *generator*. Nothing else in your working folder is sent to the registry: no generated or
imported datasets, no `_key/` folders, no notes, state files or `.env`. The image makes its own
seed-42 dataset when it is built. If the app needs another file at runtime, add it to the list.

## How the app is configured here

| Setting | Value | Reason |
|---|---|---|
| `APP_SIGN_IN` | `password` | Required before any host name other than localhost |
| `APP_ALLOWED_HOSTS`, `APP_ALLOWED_ORIGINS` | The app's own `*.azurecontainerapps.io` name | The service refuses other host names |
| `APP_COOKIE_SECURE` | `true` | HTTPS only |
| `MODEL_PROVIDER`, `MODEL_ID` | `azure`, `gpt-6.2-sol` | Matches the deployment on `ledger-lens` |
| `EMAIL_MODE` | `outbox` | Nothing leaves the system, as the hackathon rules require |
| Replicas | exactly 1 | Runs, schedules and sandbox state live in the process |

The image generates the made-up dataset at build time (`make data`, seed 42). The container
migrates the database on start, then creates the admin from `ADMIN_EMAIL` and `ADMIN_PASSWORD`
only if that user does not exist, so a restart never resets a password.

## Known limits and trade-offs

| Item | Detail | Next step |
|---|---|---|
| PostgreSQL is public | Firewall rule "Azure services" plus TLS plus a random 32-character password | Put the database and the environment in a VNet with a private endpoint |
| Registry admin login | Needed because Contributor cannot assign roles | With Owner or User Access Administrator, use a managed identity with AcrPull |
| Secrets are Container Apps secrets | Key Vault needs a role assignment for the app's identity | Move them to Key Vault once a role can be granted |
| Neo4j data is ephemeral by default | The graph is rebuilt from the data; Neo4j on SMB shares can fail on file locking | `neo4j_persistent = true` to try an Azure Files volume |
| Local state | `terraform.tfstate` holds secrets | Copy `backend.tf.example` to `backend.tf` for shared state |
| Probes are TCP | The app answers only its own host name, which probes do not send | None needed |
| `az acr build` runs from your machine | Needs the Azure CLI signed in | Build in CI and pass the image tag instead |
