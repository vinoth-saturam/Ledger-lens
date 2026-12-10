# ShelfGuard web application

The use case as an application: `frontend/` (ROIzor Studio's screens) and `service/` (FastAPI) around the same blocks that `make eval` runs. PostgreSQL holds what must outlast a run.

```
browser ──► service/ (FastAPI, 127.0.0.1) ──► usecase.run.run_usecase() ──► blocks (DuckDB in memory)
                      │                                                         │
                      └──► PostgreSQL "shelfguard_app"                          └──► outbox/app/<dataset>/
```

The pipeline never needs the database: `make check`, `data`, `eval` and `demo` work without it.

## First-time setup

```bash
make setup                      # Python packages
make data                       # if data/out does not exist yet
bash service/setup_db.sh        # once; asks for your sudo password, writes APP_DATABASE_URL to .env
make app-db                     # create the tables
make app-user EMAIL=you@company.com NAME="Your Name" ROLE=admin   # asks for a password
```

`setup_db.sh` assumes PostgreSQL on port 5532 (`APP_DB_PORT=5432 bash service/setup_db.sh` for another). To use a database you already have, put `APP_DATABASE_URL` in `.env` yourself.

## Run

| Command | What |
|---|---|
| `make api` and, in a second terminal, `make ui` | Development: open http://localhost:5173 |
| `make app` | One process: builds the front end and serves everything on http://127.0.0.1:8000 |

## Signing in

| `APP_SIGN_IN` in `.env` | Sign-in screen | Use for |
|---|---|---|
| `email` (default) | Email only, as the Studio was. Only accounts made with `make app-user` get in | This machine only: anyone who knows an email gets in. The service refuses to start with other host names |
| `password` | Email and password | Anything a client uses |

## The screens and where their data comes from

| Screen | What it shows or does |
|---|---|
| New use case, "Draft it" | The model in `.env` keeps the picked kind (or picks one) and writes its fields from the description (`draft.py`). It never writes the filing limit, guardrails or rollback. With no usable model, simple rules draft it and the screen says why. 20 drafts per user in 5 minutes; each call's cost is in `audit_log` |
| New use case | CPG, Commercial finance; the Process Automation fields are proposed from the dataset (the filing limit comes from `meta.json`) |
| Design | The 18 pipeline steps and the analyst queue. A step's properties are its block's settings; empty means the default. Connections are typed: a step connects after another only if the data it takes (its manifest's inputs) is produced there or earlier; other steps are greyed out with the reason. Each connection also fires on success (default), failure or completion, as in Azure Data Factory, or on yes / no after a block that answers a question (`check_condition`); the trigger's connections fire on success only. Blocks that work in any use case (`blocks/layers.yaml`, for example `notify_email`) are offered in the library. The saved canvas is what runs (`service/canvas_flow.py`): each card is a step, each connection says when a step follows another, and a card not reached from the trigger does not run. A smaller flow (a subject area's starter flow) can be tested, but only the full pipeline can go live; pipeline steps follow each other on success only, and an Email notify card replaces the Trigger's email setting. Only Process Automation is offered, as it is the only kind with blocks behind it |
| Test run | A dry run on the active dataset; each card shows its real time. Refused if a pipeline step is off or missing |
| Report, Overview | Figures from the latest run, by week, month or quarter (complete periods only); held cases to decide |
| Report, other tabs | The six client reports below |
| Runs | Test, sandbox and live runs from the database |
| Manage | Sandbox (dry runs on up to six datasets), go live, run now, pause, switch off. A refusal is written into History with the reason |
| Message at the bottom | After Go live, Sandbox, Run now, Pause or Switch off: the refusal, or the run's progress and result |
| A step's properties | "Last run": status, time, model calls, notes, reads, writes, decisions and a sample of its output. "Run up to this step" is a dry run that stops there and never counts as a test run |
| Runs, "Results" | Every deduction of one run with its finding, route, calculation and evidence (open a citation to read it), and the run log |
| Library, Blocks and Data | Two business areas and their subject areas (below); the active dataset's tables with row counts and their first rows; buttons to the area's reports |
| Rail: Deployments | Every use case; open one or start another |
| Rail: Monitor | Runs of every use case, notifications, and the audit trail (admins) |
| Rail: KPIs, Configure | The measures from the latest run with their definitions (from `graph/ontology.yaml`); datasets (an admin picks the active one), model, email set-up and users |

Playground and Automation studio on the rail are not built.

## Business areas and reports

One use case and one pipeline. A subject area is a view of it: its tables, its steps and its reports. They are listed in `studio.business_areas`.

| Business area (user) | Subject area | Reports |
|---|---|---|
| Commercial finance (deductions analyst) | Promotion deductions (the whole pipeline) | Retailer scorecard, Analyst queue |
| | Dispute recovery | Dispute ledger, Analyst queue |
| Key account management (key account manager) | Promotion agreements | Agreement register |
| | Store execution | Store compliance |
| | Sales performance | Promotion sales lift |

The Blocks tab lists, for each subject area, the steps that are its own and, in a collapsed group "Needs these steps first", the steps they cannot run without. `studio.upstream` works the prerequisites out from the `$step.field` wiring in `usecase/usecase.yaml`, and `load` is always one, so the list is never out of date. The canvas still shows the whole flow, because those steps cannot run alone. For example, Store compliance is made by `notes` and `kpis`; `kpis` reads the agreement terms, so `load`, `parse`, `extract` and `agreements` come first (a test runs exactly the listed steps and gets the table).

| Report | From | Behind a row |
|---|---|---|
| Retailer scorecard | Findings of the latest run; the ledger | That retailer's deductions with their calculation |
| Analyst queue | Open cases (made by live runs) | The case's evidence |
| Dispute ledger | Disputes (made by live runs and approvals) | The evidence pack |
| Agreement register | `consolidate_amendments`' output of the latest run | Each term, the file that set it and the line |
| Store compliance | `kpi.agreement_month_compliance`, `kpi.store_month_compliance` | Each store, its visit ids and any rep note that overrode a tick |
| Promotion sales lift | `kpi.promo_sales_lift` (supporting evidence only) | Week by week |

`reports.py` only counts, adds up and lays out what the blocks produced. Every table exports to CSV; text that a spreadsheet would run as a formula is escaped. Any signed-in role can read the reports.

The run's store is discarded when it ends, so the runner copies the three KPI tables into the database first (`run_usecase(on_store=...)`). A step run does not keep them. A run made before migration 0004 has none: run the use case again.

## Several use cases

| Rule | Where |
|---|---|
| A new use case is added beside the others, never over them | `studio_api.save_spec` |
| Each has its own flow, settings, schedule, stage, history and runs | `use_cases`, `runs.use_case_id` |
| One can be live at a time; the analyst queue, the ledger and the outbox belong to the dataset, so nothing is filed twice | `studio_api._other_live` |
| Only a Process Automation use case can go live: this pipeline is the only one there is | `studio_api._move` |

## Email notifications

On the Trigger step: "Email these people" (up to 10) and "Email them" (every live run, when cases are held, when a run fails). "Send a test email" tries it. The message carries the run's findings as a CSV, never a dispute pack.

| `EMAIL_MODE` in `.env` | What happens |
|---|---|
| `outbox` (default) | A `.eml` file in `outbox/app/notifications/`. Nothing is sent |
| `smtp` | Also sent, over TLS, only to `EMAIL_ALLOWED_TO` |

`smtp` sends data off the machine. The hackathon rule is that emails are written to the outbox and never sent (handbook section 8), so keep `outbox` for the demo and judging.

```
EMAIL_MODE=smtp
SMTP_HOST=smtp.office365.com
SMTP_PORT=587
SMTP_USER=you@company.com
SMTP_PASSWORD=<app password>
EMAIL_ALLOWED_TO=you@company.com
```

| Rule | Where |
|---|---|
| The server decides the stage, not the browser | `studio_api.py` |
| A live run needs a clean dry run with today's settings: no valid deduction filed, every filing cited | `studio_api._live_jobs`, `runner.submit_gated` |
| Findings within the limit are filed unattended; only held cases wait for a person (not an approval step) | `blocks/route_by_limits` |
| Nothing is filed twice: the ledger goes to the filing block as `dispute_history.csv` | `runner.py` |
| Safety settings (permissions, guardrails, hold_unclear, the limit's source) are never editable | `config.LOCKED_SETTINGS` |
| Schedules on the trigger are run by the service while it is up, in the machine's time | `main._clock` |

| In the Report | Button | Records |
|---|---|---|
| Over the limit, or another held case the rules found invalid or partial | Approve / Reject | Files the dispute / accepts the deduction |
| No agreement, not enough evidence | Ask for information / Accept deduction | Case waits / accepts the deduction |

| Role | May |
|---|---|
| Administrator | Everything, including settings and going live |
| Deductions analyst | Edit the flow's layout, test, sandbox, decide cases |
| Key account manager | Read everything; add notes through the API |

## Not on a screen yet

The API has these; the Studio has no place for them: recording a dispute as won or lost, case history and notes, managing users and adding a dataset. The Report lists 20 held cases at a time. The older routes `/api/usecase` and `/api/flow` are no longer used by the screens and should be removed before hand-over.

## Database

| Table | Holds |
|---|---|
| `users`, `auth_sessions` | Accounts (scrypt password hashes) and sessions (token hashes) |
| `app_config`, `datasets`, `setting_overrides` | How this installation is set up |
| `use_cases` | Each use case as the Studio saves it, with its settings and whether it is live |
| `notifications` | Every notification: to whom, written or sent or failed, and why |
| `runs`, `run_steps`, `run_findings` | Every run, what each step did, and all findings with evidence |
| `run_compliance`, `run_store_compliance`, `run_sales_lift` | Each run's KPI tables, for the reports. About 8,000 rows a run on the made-up data; nothing deletes old ones yet |
| `cases`, `case_events` | One work item per deduction, and its full history |
| `disputes` | The ledger: amount, status, recovered amount, evidence pack |
| `audit_log` | Who changed what, and when |

Change the schema by editing `models.py`, then adding a migration under `migrations/versions/`. Block descriptions and the flow are not copied into the database: they are read from the repo, so they cannot drift.

## Security

- The service listens on 127.0.0.1 only, refuses unknown host names and cross-site writes, and sends no CORS headers.
- Sessions are HttpOnly, SameSite=Strict cookies. Five wrong passwords lock that address and email out for five minutes.
- Safety settings (permissions, guardrails, hold_unclear, the limit's source) cannot be changed in the app.
- The service never opens an answer key, and no model key reaches the browser.

## Before a client uses it on their own network

This build is for one machine. Putting it on a network needs: HTTPS in front (with `APP_COOKIE_SECURE=true` and `APP_ALLOWED_HOSTS` set), database backups, a process manager, and a shared login throttle if more than one process runs. Real client data would also need the loader and its checks reviewed; the app has only run on made-up data.
