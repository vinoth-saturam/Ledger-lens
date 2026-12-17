# Run guide: ShelfGuard, step by step

ShelfGuard checks promotion deductions against signed agreements and field evidence, files disputes for the ones that were not earned, and sends what it cannot settle to an analyst. This guide takes a person who has never seen the repository from a clean machine to a working run, locally and in the cloud.

What is tested, and what is not, is marked in each section. Where a step was not run, it says so.

## 1. What is in the repository

| Component | Folder | What it is |
|---|---|---|
| Simulator | `data/` (`generate.py`, `gen/`) | Makes the made-up retailer, agreement, deduction and visit data. Same seed, same files. The answer key goes to `OUT/_key/` and the system never reads it |
| Agent | `blocks/review_unclear_cases/`, `contract/agent.py` | The model reads only the unclear cases, with a cap. Anything it cannot settle goes to the analyst |
| Pipeline (back end logic) | `blocks/`, `usecase/usecase.yaml`, `contract/` | 27 steps. Code decides and computes all money; a model only reads text |
| Web back end | `service/` | FastAPI service, PostgreSQL for users, runs and cases |
| Front end | `frontend/` | React screens (Studio): sign-in, design, test run, report, analyst queue |
| Deployment | `deploy/` | Dockerfile, Terraform for Azure, deploy and smoke-test scripts |
| Research | `research/` | Evaluation (`eval.py`), the scorecard, the decision note |

## 2. Prerequisites

| Need | For | Notes |
|---|---|---|
| Python 3.11 or newer (the repo pins 3.12) | everything | |
| [uv](https://docs.astral.sh/uv/) | `make setup` | installs the packages into `.venv` |
| `make` | the shortcuts | On Windows without `make`, run the commands in the right-hand column of section 4 |
| Node 20.19 or newer (22 in CI and Docker) | the front end | only for `make ui` or `make app` |
| PostgreSQL 16 | the web app only | not needed for `make check`, `data`, `eval` or `demo` |
| Docker | the container route (section 7) | |
| Azure CLI and Terraform 1.6 or newer | the Azure route (section 6) | |

## 3. Get the code and the settings

```bash
git clone https://github.com/vinoth-saturam/Ledger-lens.git
cd Ledger-lens
git checkout final          # the submitted version
make setup
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
```

`.env` is never committed. **With `MODEL_PROVIDER` empty, everything runs offline with no model and no keys.** That is the default and the way the judges' checks run.

### Settings, by what you want to do

| You want to | Set in `.env` |
|---|---|
| Run offline (default) | nothing |
| Use Azure OpenAI (we used `gpt-6.2-sol`) | `MODEL_PROVIDER=azure`, `MODEL_ID=gpt-6.2-sol`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` |
| Use Claude on AWS Bedrock | `MODEL_PROVIDER=bedrock`, `AWS_REGION`, and credentials through `AWS_SHARED_CREDENTIALS_FILE` or the standard `AWS_*` variables |
| Use Claude on Microsoft Foundry | `MODEL_PROVIDER=foundry`, `ANTHROPIC_FOUNDRY_RESOURCE`, `ANTHROPIC_FOUNDRY_API_KEY` |
| Use a direct API | `MODEL_PROVIDER=anthropic` with `ANTHROPIC_API_KEY`, or `openai` with `OPENAI_API_KEY` |
| Cap spending for one run | `MODEL_BUDGET_USD` (default 2.00 when empty) |
| Get real cost figures | `MODEL_PRICE_PER_MTOK=input,output` in dollars per million tokens, from the provider's price page. Without it cost uses a placeholder price and is flagged |
| Run the web app | `APP_DATABASE_URL` (written for you by `bash service/setup_db.sh`), `APP_SIGN_IN`, `APP_ALLOWED_HOSTS`, `APP_ALLOWED_ORIGINS` |
| Keep email local | `EMAIL_MODE=outbox` (default). Nothing leaves the machine |

Never put keys anywhere except `.env`.

## 4. Run the pipeline (no database, no cloud)

Run these from the repository folder. The right-hand column is the same thing without `make`.

| Step | With make | Without make |
|---|---|---|
| Check the code | `make check` | `uv run ruff format --check .` then `uv run ruff check .` then `uv run mypy` then `MODEL_PROVIDER= uv run pytest` |
| Make the data | `make data SEED=42 OUT=data/out` | `uv run python data/generate.py --seed 42 --out data/out` |
| Evaluate | `make eval DATA_DIR=data/out` | `uv run python -m research.eval --data-dir data/out` |
| Dry-run the use case | `make demo DATA_DIR=data/out` | `uv run python -m usecase.run usecase/usecase.yaml --dry-run --data-dir data/out` |

### What a good run looks like (seed 42, offline)

- `make eval` ends with `Run ok: 27/27 steps, 0 model calls` and writes `research/results.json` and `research/scorecard.md`.
- The pass-test table in the scorecard shows five PASS lines: agreements 585/585, planted findings 120/120, filed automatically and right 110/120, valid deductions filed 0, evidence 110/110.
- `make demo` prints `Run ok: 27/27 steps` and ends with the held cases: 35 held, about 3,555,897 expected to be recovered.
- `make check` takes about 12 minutes. It is the longest step.

### Try a real filing and the analyst queue

```bash
uv run python -m usecase.run usecase/usecase.yaml --no-dry-run --approve ask --data-dir data/out
cat outbox/dispute_D0004.md                 # one case filed automatically
grep D0060 outbox/analyst_queue.csv         # one sent to the analyst: over the filing limit
```

Nothing is sent anywhere. Dispute packs are written to the local `outbox/` folder.

### Other data and the model

- Another seed: `make data SEED=123 OUT=data/out123`, then `make eval DATA_DIR=data/out123`.
- With a model: set the provider in `.env`, then rerun `make eval`. On the clean data the model is not needed (0 calls). It is used on typing errors, which is what the research in `research/decision_note.md` measures.
- Messy data (typing errors in references): `uv run python -m research.experiments.noisy_data --src data/out --out data/out_noisy`, then evaluate `data/out_noisy`. With a live model this costs about $2.

Every `make eval` rewrites `research/scorecard.md` and `research/results.json`, both tracked. Use `--out other.md` (and `--results-out`) to keep the committed ones, or restore them afterwards.

## 5. Run the web app locally

Needs PostgreSQL. The pipeline itself does not.

**One command (Docker runs PostgreSQL for you):**

| System | Once | Start |
|---|---|---|
| Ubuntu, Debian, macOS, WSL | `bash scripts/setup.sh` | `bash scripts/start.sh` |
| Windows PowerShell | `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1` | `powershell -ExecutionPolicy Bypass -File scripts\start.ps1` |

Setup makes `.env`, installs packages, generates `data/out` (seed 42), starts PostgreSQL in Docker, builds the front end and makes an admin user (password printed once). Add `--pipeline-only` / `-PipelineOnly` to skip Docker, Node and the database. The steps below are the same thing by hand.

```bash
make data                                   # if data/out does not exist yet
bash service/setup_db.sh                    # once; writes APP_DATABASE_URL to .env
make app-db                                 # creates the tables
make app-user EMAIL=you@company.com NAME="Your Name" ROLE=admin    # asks for a password
make app                                    # builds the front end, serves http://127.0.0.1:8000
```

For development, run `make api` and, in a second terminal, `make ui`, then open http://localhost:5173.

Sign in with the account you made. In the app: open the use case, start a **Test run** (a dry run), then open **Report** and **Runs**. Held cases appear in the analyst queue. More detail is in `service/README.md`.

## 6. Run on Azure (tested by the team)

This is the route `deploy/` implements. It runs the web app as an Azure Container App, with PostgreSQL, a private Neo4j, Azure Files for the outbox and run records, and Azure OpenAI for the model. The full description is in `deploy/README.md`.

**It is written for the team's own subscription.** The resource group `rg-hack-ledger-lens`, the Log Analytics workspace and the Azure OpenAI account `ledger-lens` must already exist, and the account that deploys needs Contributor on that group. To use another subscription, set `ARM_SUBSCRIPTION_ID` and the names of those existing resources in `terraform.tfvars` (the commented block at the end of `terraform.tfvars.example` lists each one). If the apply says the PostgreSQL size is not available, set `database_location` to another region.

```bash
az login
cd deploy/terraform
cp terraform.tfvars.example terraform.tfvars    # set admin_email
cd ../..
bash deploy/scripts/deploy.sh                   # init, plan, ask, apply, smoke test
```

- First run: 15 to 25 minutes (PostgreSQL, then the image build). Later runs rebuild the image only if the source changed.
- URL: `terraform -chdir=deploy/terraform output -raw app_url`
- Admin password: `terraform -chdir=deploy/terraform output -raw admin_password`
- Logs: `az containerapp logs show -g rg-hack-ledger-lens -n shelfguard-web --follow`
- Remove everything: `bash deploy/scripts/destroy.sh`

**Check it works:** `bash deploy/scripts/smoke_test.sh` checks `/api/health`, the front end, the admin sign-in, the warehouse and Neo4j. Add `--run` (or deploy with `deploy.sh --verify`) to also start a dry-run test run and check what the statement scores: every step ok, a finding for every deduction, no valid deduction filed, every auto filing cites evidence, and at least 72 auto-filed on the seed-42 data. It takes minutes and uses the deployment's model.

**Which commit is live:** `terraform -chdir=deploy/terraform output -raw deployed_commit`. Use `deploy.sh --require-clean` so the image is built from a commit, not from uncommitted changes (those are marked `-dirty`).

**Go back to an earlier image:** `bash deploy/scripts/rollback.sh` lists the images; `bash deploy/scripts/rollback.sh <tag>` deploys one without rebuilding.

**Pushing to git does not deploy.** Azure changes only when someone runs `deploy.sh`. The one GitHub workflow runs `make check`, the front-end check and a check of the `deploy/` files (Terraform format and validate, shellcheck) on pull requests, and never touches Azure.

## 7. Run in any other cloud (container route, not tested here)

We built and ran only the Azure route. The same container should run on any service that runs containers (AWS ECS or App Runner, Google Cloud Run, Kubernetes) given a PostgreSQL database. **We did not run these, so treat the steps below as the intended route, not a verified one.**

1. Build the image from the repository root (it builds the front end, installs the packages and generates the seed-42 data):
   ```bash
   docker build -f deploy/docker/Dockerfile -t shelfguard:latest .
   ```
2. Create a PostgreSQL 16 database and give the service its connection string as `APP_DATABASE_URL`.
3. Start the container on port 8000 with these settings:

   | Variable | Value |
   |---|---|
   | `APP_DATABASE_URL` | `postgresql://user:password@host:5432/shelfguard_app` |
   | `APP_SIGN_IN` | `password` (required before any host name other than localhost) |
   | `APP_ALLOWED_HOSTS` | the service's public host name |
   | `APP_ALLOWED_ORIGINS` | `https://` and that host name |
   | `APP_COOKIE_SECURE` | `true` |
   | `ADMIN_EMAIL`, `ADMIN_PASSWORD` | the first admin, created once if it does not exist |
   | `EMAIL_MODE` | `outbox` |
   | model settings | from section 3 (for AWS: `MODEL_PROVIDER=bedrock`, `AWS_REGION` and a role or keys) |

4. Run exactly **one** replica. Runs, schedules and sandbox state live in the process.
5. On start the container migrates the database and creates the admin, then serves. Open the service URL and check `/api/health` returns 200.
6. Keep `outbox/` and `runs/` on a volume if you want them to survive restarts.

Neo4j and a separate warehouse database are optional. Without them the app says so in the run log and carries on.

## 8. Known limits and common problems

| Problem | Cause and fix |
|---|---|
| Three studio and service tests fail on Windows with `WinError 1314` | Windows blocks symbolic links without Developer Mode or administrator rights. Turn on Developer Mode, or run on Linux or macOS. The pipeline commands are not affected |
| `make: command not found` on Windows | Use the "Without make" column in section 4 |
| `make check` is slow | It runs about 723 tests, about 12 minutes |
| Scorecard or `results.json` changed after a run | `make eval` rewrites both. Restore them with `git checkout research/scorecard.md research/results.json` |
| Service refuses to start with another host name | Set `APP_SIGN_IN=password` and `APP_ALLOWED_HOSTS` |
| Model calls fail or stay at 0 | `MODEL_PROVIDER` is empty (offline by design), or the endpoint or key is wrong. The run log says which |
| Cost shows as a placeholder | Set `MODEL_PRICE_PER_MTOK` |
| Azure: PostgreSQL is public | Protected by TLS, a firewall rule and a random 32-character password. A private network is the next step. See `deploy/README.md` |
| Azure: Terraform state is local | `terraform.tfstate` holds secrets. Copy `backend.tf.example` to `backend.tf` for shared state |

## 9. Where to read more

| Document | For |
|---|---|
| `README.md` | the overview, the finding rules, the pass test |
| `research/decision_note.md` | the question, methods, results, decision and what failed |
| `research/scorecard.md` | the numbers, with and without each technique |
| `usecase/usecase.yaml` | the use case spec |
| `service/README.md` | the web app in detail |
| `deploy/README.md` | the Azure deployment in detail |
| `docs/ShelfGuard_Architecture_Guide.pdf` | a plain-language guide for readers who are new to AI |
| `docs/INTERFACES.md` | the data shapes and the step wiring |

## 10. Checks on Bitbucket Pipelines

`bitbucket-pipelines.yml` runs four checks in parallel on every pull request, on `main` and on the tag `final`. Nothing in it uses Azure, a model key or any secret.

| Check | What it runs | About |
|---|---|---|
| `make check` | ruff format, ruff lint, mypy, all tests | 13 min |
| Front end | `make ui-check`: type check and production build | 2 min |
| Offline gate | `deploy/scripts/ci_offline_gate.sh`: `make data` on a fresh seed, `make eval` (five PASS lines), `make demo` (nothing in the outbox), `make eval` with no `_key/` | 4 min |
| Deployment files | `deploy/scripts/ci_deploy_files.sh`: Terraform format and validate, shellcheck, `.dockerignore` is an allowlist, no state files, `.env` or answer keys tracked | 2 min |

The last two run the same scripts you can run here: `bash deploy/scripts/ci_offline_gate.sh` and `bash deploy/scripts/ci_deploy_files.sh`.

**To turn it on** (a repository admin does this in Bitbucket; nothing here can):

1. Repository settings, Pipelines, Settings: enable Pipelines.
2. Repository settings, Branch restrictions, `main`: add the merge check "Check the last build result for the source branch", so a pull request cannot merge with a failing build.
3. Run it once by hand: Pipelines, Run pipeline, `custom: all-checks`.

**Build minutes.** Every run uses about 21 build minutes (the four checks add up, even in parallel). The Free plan includes 50 minutes a month and the Standard plan 2,500. Check the workspace plan before turning on the merge check. To spend less, keep only `make check` and the offline gate on pull requests and move the other two to `main` and `final`.

**Not checked in Pipelines:** the Docker image build (it needs the registry), the Azure deployment and the live smoke test. Those run from a machine signed in to Azure: `bash deploy/scripts/deploy.sh --verify`.

The earlier GitHub workflow in `.github/workflows/check.yml` is unchanged and runs only if the repository is also on GitHub.
