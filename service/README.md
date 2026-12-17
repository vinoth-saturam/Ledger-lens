# ShelfGuard web application

The use case as an application: `frontend/` (ROIzor Studio's screens) and `service/` (FastAPI) around the same blocks that `make eval` runs. PostgreSQL holds what must outlast a run.

```
browser ──► service/ (FastAPI, 127.0.0.1) ──► usecase.run.run_usecase() ──► blocks (DuckDB in memory)
                      │                                                         │
                      ├──► PostgreSQL "shelfguard_app"                          └──► outbox/app/<dataset>/
                      ├──► Warehouse (2nd PostgreSQL): ds_<dataset>_{raw,clean,kpi,semantic}
                      └──► Neo4j: ontology, area and KPI lineage, knowledge graph per dataset
```

The pipeline never needs the database, the warehouse or Neo4j: `make check`, `data`, `eval` and `demo` work without them. With the warehouse or Neo4j not configured, the runner says so in the run log and goes on.

## How a run goes

| Step | Where |
|---|---|
| A route makes the `Run` row: `/studio/test-run`, `/studio/live-run`, a Sandbox or Go-live move in `PUT /studio/spec`, or the schedule (`main._clock`) | `studio_api.py` |
| One worker thread runs one run at a time | `runner.Runner` |
| `usecase/usecase.yaml` (27 steps: load, parse, extract, agreements, graph, notes, kpis, match, refs, rules, agent, final, verify, selfcheck, route, cap, file, rollback, outcomes, forecast, roi, anomaly, visitplan, score, opportunities, reorder, passthrough) gets the 4 insight steps of `usecase/insights.yaml` appended (semantic, proposals, approved, recommend). `make eval` and `make demo` never run those 4 | `runner._execute` |
| The saved canvas then rewrites the step list: cards not reached from the trigger are dropped, connections become success, failure, completion or yes/no triggers | `canvas_flow.flow_steps` |
| Settings are merged: the use case's overrides, then what the database gives the insight steps (areas, ontology, KPIs approved or rejected) | `insights.run_settings` |
| `run_usecase()` runs; a live run is not a dry run and writes to `outbox/app/<dataset>/`, with the ledger staged as `dispute_history.csv` so nothing is filed twice | `runner._execute` |
| After it: findings, steps, cases and disputes (`ingest`); the three KPI tables (`save_kpis`); the semantic layer, KPI proposals, computed KPIs and recommendations (`insights.persist`); warehouse and Neo4j sync; notifications; audit entry | `runner.py` |
| Go live runs a dry run first and refuses if a valid deduction would be filed or a filing is not cited | `Runner.submit_gated` |

Routers: `/api` (auth, datasets, runs, findings, cases, disputes, users, audit), `/api/studio` (workspace and catalog, activity, spec, test and live runs, reports, upload, draft, monitor, configure), `/api/insights` (areas, KPIs and decisions, semantic layer, warehouse preview, graph and lineage, why and explain).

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
| Design | The pipeline steps (a new use case's canvas draws the statement's 19 steps and the analyst queue: the eight report-only steps belong to Subject Areas of their own, and the four insight steps to the business ones), the 4 insight cards (semantic layer, KPI suggestions, approved KPIs, and AI recommendations last) and the analyst queue. A step's properties are its block's settings; empty means the default. Connections are typed: a step connects after another only if the data it takes (its manifest's inputs) is produced there or earlier; other steps are greyed out with the reason. Each connection also fires on success (default), failure or completion, as in Azure Data Factory, or on yes / no after a block that answers a question (`check_condition`); the trigger's connections fire on success only. Blocks that work in any use case (`blocks/layers.yaml`, for example `notify_email`) are offered in the library. The saved canvas is what runs (`service/canvas_flow.py`): each card is a step, each connection says when a step follows another, and a card not reached from the trigger does not run. A smaller flow (a subject area's starter flow) can be tested, but only the full pipeline can go live; pipeline steps follow each other on success only, and an Email notify card replaces the Trigger's email setting. Only Process Automation is offered, as it is the only kind with blocks behind it |
| Upload file card | Wired between the Trigger and Load the data, it makes the run read an uploaded Statement 3 dataset instead of the active one (`canvas_flow.upload_dataset_id`; only one such card may be connected). Admin only. Files go up with `POST /studio/upload`, `PUT /studio/upload/{id}/file`, `POST /studio/upload/{id}/finish`; `upload_data.check` requires every CSV of `load_tables` with its columns, `meta.json` (statement 3, seed, `as_of_date`, `params.auto_file_limit_inr`), and at least 120 agreement originals `A001…` with no gaps, plus amendments numbered from 1. The folder is registered as dataset `import_<id>` |
| Test run | A dry run on the active dataset; each card shows its real time. Refused if a pipeline step is off or missing |
| Report, Overview | Promotion deductions only: approved KPIs and AI recommendations first, as in the other Subject Areas, then figures from the latest run, by week, month or quarter (complete periods only); held cases to decide. The KPI cards are the KPIs the service measured (`kpis` in each period), so they follow the data of the latest run and never the order of the Subject Areas. ShelfGuard Report has no Overview: it opens on Run results |
| Report, other tabs | The client reports below. A subject area you added shows its approved KPIs, KPI suggestions and the latest run's results (`SubjectReport`) |
| Runs | Test, sandbox and live runs from the database |
| Manage | Sandbox (dry runs on up to six datasets), go live, run now, pause, switch off. A refusal is written into History with the reason |
| Message at the bottom | After Go live, Sandbox, Run now, Pause or Switch off: the refusal, or the run's progress and result |
| A step's properties | "Last run": status, time, model calls, notes, reads, writes, decisions and a sample of its output. "Run up to this step" is a dry run that stops there and never counts as a test run |
| Runs, "Results" | Every deduction of one run with its finding, route, calculation and evidence (open a citation to read it), and the run log |
| Library, Blocks, Data and Subject Areas | The business areas and their subject areas (below), including ones people added ("Add a Subject Area", with edit and delete for those); the active dataset's tables with row counts and their first rows; buttons to the area's reports |
| Rail: Deployments | Every use case; open one or start another |
| Rail: Monitor | Boxes for Runs (selected first), Notifications and the Audit trail (admins); the selected one's table shows below |
| Rail: Playground | Ask anything about the whole application, narrowed to a use case, Business Area, Subject Area or chosen KPIs (see "The Playground") |
| Rail: KPIs | Three boxes (Approved KPIs, Waiting for approval, Turned down) pick what shows below; they, the search and the Business Area filter stay on top while the page scrolls. The list is grouped by Business and Subject Area. Approved KPIs show their latest value (by month: the latest month and its change from the month before). An admin or analyst approves or turns down (with a reason) a suggestion here, or reopens one: `POST /api/insights/kpis/{id}/decision` |
| Rail: Configure | One page that follows the data. **1 Datasets**: every dataset with where it came from, its size, its quality verdict and "Use this data" (admin); "Upload dataset" takes the layout of `data/out` and keeps it in `data/import_<id>`; "Generate sample data" runs `data/generate.py` for a seed into `data/seed_<n>`. Both are checked as soon as they arrive. **2 Data quality**: choose a dataset and check it: the files a run needs, ten quality checks and the verdict (see "Data quality"), beside the recommendation of Qualdo. **3 Data source**: data source → raw → clean → KPI → quality checks → reports; each layer's tables open in full, and a picked report draws only the tables and approved KPIs it is made from (`lineage.py`, read from `usecase.yaml` and the manifests). With no report picked: the Business map, the tables, and the knowledge graph from Neo4j. The three boxes stay on top and mark the part being read. Part 3 always reads the active dataset, not the open canvas's Upload file card; when they differ the page says so |
| Profile menu: Settings | General (setup checklist for the dataset, model, warehouse, knowledge graph and email, with the fix for each), Model, Email and Users (admins). Settings from `.env` are shown, never edited; keys and passwords never |

Automation studio on the rail is not built.

## Data quality

`quality.py` checks the data at both ends of a run.

**Before a run: is this dataset fit for the use case?** `POST /api/studio/datasets/{id}/quality` (admin or analyst) keeps the answer with the dataset. It reads the files, never changes them, never opens `_key/`, and calls no model.

| Check | Fails or warns when |
|---|---|
| Required files | One of the six CSVs, `meta.json` or the 120 agreement originals is missing. The row checks are then skipped |
| File names | An agreement's number is missing or an amendment is skipped (fails); a file looks misnamed, such as `Stores (1).csv` (warns). Extra tables are allowed |
| Duplicate files | Two files have the same content |
| File format | Not UTF-8, a column missing, rows not as wide as the header, or `meta.json` incomplete. The row checks are then skipped |
| Completeness, validity, uniqueness, consistency, timeliness | `load_tables` would keep a row out: the checks run that block, so the screen and a run cannot disagree |
| Agreement files | `parse_agreement_terms` cannot read a term |
| Volume | Fewer rows than the statement's minimum sizes |

| Verdict | Meaning |
|---|---|
| Fit for use | Every check passed |
| Has gaps | A run works, but some rows are left out; left-out deductions get no finding and do not reach the analyst queue |
| Not fit | A file check fails, or a check loses more than 10% of a table the findings need |

The service makes all the checks at once, in about two seconds. The screen then shows them one by one, a second each, so they can be followed; "Skip to the result" ends that.

**After a run: do the finished tables hold together?** `GET /api/insights/warehouse/quality` reads the last run's tables from the warehouse (so it needs the warehouse) and changes nothing.

| Check | Looks for |
|---|---|
| Nothing lost on the way | Raw rows that did not reach their clean table |
| KPI tables are filled | An empty compliance or ledger table |
| Every KPI row links back | A deduction, store, retailer or product id the clean tables do not know |
| Figures are possible | A compliance rate outside 0 to 1, an amount below zero |
| The ledger keeps the rules | A dispute larger than its deduction, or an automatic filing over the limit or without an invalid or partial finding |

The verdicts advise; they never block a run, and findings, filing and `make eval` are the same with or without it. The page recommends **Qualdo**, Saturam's data quality product, for watching live pipelines all the time. The card beside the checks sets what is checked here against what Qualdo adds and says which version is needed when; its claims are those of qualdo.ai, read in December 2026 (`Qualdo.tsx`). It is a recommendation with links: the app is not connected to Qualdo and sends it nothing.

## Business areas and reports

One use case and one pipeline. A subject area is a view of it: its tables, its steps and its reports. **ShelfGuard Report** is the first one and stands for the statement itself: its canvas is the six stages the statement lists (`studio.STATEMENT_STEPS`) and nothing else, a new use case opens on it, and its Report screen has no business Overview, only Run results and Validation. Every other subject area is a business view: its KPIs, KPI suggestions and the reports of its own figures. The built-in ones are listed in `studio.business_areas` and seeded into the database by `insights.BUILTIN`; blocks are sorted into core, area and subject layers in `blocks/layers.yaml`.

| Business area (user) | Subject area | Reports |
|---|---|---|
| Commercial finance (deductions analyst) | **ShelfGuard Report** (the statement's use case, first: only its 19 steps, no KPI-insight cards) | Run results, Validation |
| | Promotion deductions (the whole pipeline, with KPI suggestions) | Retailer scorecard, Analyst queue |
| | Dispute recovery | Dispute ledger, Analyst queue |
| | Recovery forecast | Recovery forecast, Analyst queue |
| | Promotion ROI | Promotion ROI |
| | Promotion pass-through (how much of the price-cut money reached shoppers) | Promotion pass-through |
| | Revenue opportunities (roll-up: forecast, ROI, unusual retailers, store visits, expected recovery) | Revenue opportunities |
| Key account management (key account manager) | Promotion agreements | Agreement register |
| | Store execution | Store compliance |
| | Sales performance | Promotion sales lift |

### Business and subject areas people add

| Rule | Where |
|---|---|
| "Add a Subject Area" makes a Business Area (name, description, user) or a Subject Area under any Business Area (name, a problem of at least 10 characters, up to 30 tables) | `POST /api/insights/areas`, `/areas/{key}/subjects` |
| Tables must be the standard `clean.*` / `kpi.*` ones or tables the latest semantic layer found | `insights.known_tables` |
| Only added areas can be edited or deleted. Deleting one removes its saved canvas from every use case that picked it and switches those off if live | `insights.update_subject_area`, `delete_subject_area` |
| An added subject starts from a small flow (`load`, `kpis` and what they need) and offers every block to drag in; each subject area keeps its own canvas in the spec (`subjectGraphs`) | `studio.business_areas`, `spec.ts` |
| The canvas's area and subjects scope the semantic layer, KPI suggestions and approved KPIs | `insights.canvas_scope` |

### The KPI loop

| Stage | What happens |
|---|---|
| Semantic layer | `build_semantic_layer` describes the clean and KPI tables, their joins and measures, checked against the data |
| Suggest | `propose_kpis`: rules first, then a capped agent that reads the area's problem. Code re-runs every query and drops any that fails the read-only guard |
| Decide | An admin or deductions analyst approves or rejects a KPI (`POST /api/insights/kpis/{id}/decision`) |
| Compute | `compute_approved_kpis` computes only approved KPIs, from the next run on, into `kpi.kpi_<id>` and `kpi.approved_kpis` |
| Effect | None on a finding, an amount or a filing |

### AI recommendations

The `recommend_actions_agent` block runs last and fills the "AI recommendations" section of each Subject Area's report.

| Part | What happens |
|---|---|
| What it reads | The totals of the Subject Area's report (fees paid, return on fees, missed sales, money filed and held…), the rows behind them, its approved KPIs, and the tables of every step drawn into the card. For Promotion agreements, whose report comes from the agreements and not from a table: the terms in force (fees, fee per store, dates, thresholds, amendments) |
| Reading | One or two sentences on what the report's totals mean. From the rules when there is no model |
| What to improve for a better return | Each one says what to do, why, and what it does for the business, under one of five goals: recover money, earn more from what works, cut fees that do not pay, fix store execution, strengthen the proof. It cites figures of the run; code drops any with a number or id that is not in the figures it cites |
| General good practice | Advice for this kind of work, with no figures, shown apart under its own title |
| No model, or it fails | Suggestions written by rules from the same figures, labelled "From rules, no AI" |
| Cost | Up to 8 model steps per Subject Area. Kept while the figures stay the same, so a repeat run calls no model |
| Ask again | "Get new recommendations" (admin or analyst) runs the flow up to this step as a dry run: `POST /api/insights/recommendations`; `GET` reads them |
| House rules | The `house_rules` setting in `usecase/insights.yaml` tells the agent how the work is done (INR, no approval step) |
| When it shows | Only while the card is on the canvas and connected, and only advice from the run the report shows or a newer "Get new recommendations". Take the card off and the section goes; put it back and it fills after the next run |
| What leads into it | "Compute approved KPIs" (its typed inputs) and the steps whose tables it should read, such as "Estimate promotion ROI": connect both. None of them is required: on a small canvas without "Build the semantic layer" the block lists the run's tables itself. "Get new recommendations" runs what leads into the card, and the steps on the canvas that make this Subject Area's own figures (`lineage.feed`) |
| Kept per | Use case, dataset and the canvas's own Subject Area: two canvases never show each other's |
| Older canvases | A saved canvas that has the Approved KPIs card gets the new card once; taken off, it stays off |
| Effect | None on a finding, an amount or a filing |

The Blocks tab lists, for each subject area, the steps that are its own and, in a collapsed group "Needs these steps first", the steps they cannot run without. `studio.upstream` works the prerequisites out from the `$step.field` wiring in `usecase/usecase.yaml`, and `load` is always one, so the list is never out of date. The canvas still shows the whole flow, because those steps cannot run alone. For example, Store compliance is made by `notes` and `kpis`; `kpis` reads the agreement terms, so `load`, `parse`, `extract` and `agreements` come first (a test runs exactly the listed steps and gets the table).

| Report | From | Behind a row |
|---|---|---|
| Run results | Findings of the latest run: every deduction with its finding, reason, amount, route and what held it (the same rows as Runs, Results) | The calculation and the evidence behind a deduction |
| Validation | Checks made on the latest run's findings alone (a valid deduction never auto-filed, every filing within the limit and citing every matched agreement, empty reason and 0 for the findings that need none, every deduction routed and present), then the validation part of `research/scorecard.md`: accuracy, pass test, tagged cases, cases we got wrong, run health. The service reads that file, never `_key/`; a scorecard made on another seed is labelled as the last evaluation, not this run | (none: the scorecard rows are as `make eval` wrote them) |
| Retailer scorecard | Findings of the latest run; the ledger | That retailer's deductions with their calculation |
| Analyst queue | Open cases (made by live runs) | The case's evidence |
| Dispute ledger | Disputes (made by live runs and approvals) | The evidence pack |
| Agreement register | `consolidate_amendments`' output of the latest run | Each term, the file that set it and the line |
| Store compliance | `kpi.agreement_month_compliance`, `kpi.store_month_compliance` | Each store, its visit ids and any rep note that overrode a tick |
| Promotion sales lift | `kpi.promo_sales_lift` (supporting evidence only) | Week by week |
| Promotion ROI | `estimate_promo_roi`'s estimates, kept on the run (`runs.roi`; supporting evidence only) | The calculation, and the agreement files and visits it cites |
| Promotion pass-through | `estimate_promo_pass_through`'s estimates, kept on the run (`runs.pass_through`; supporting evidence only): a ₹100 split, what to ask for in the next contract, retailers and agreements by money not passed on. Not the retailer's profit, which the data cannot show | The reason, and each store's discount and weeks live |
| Revenue opportunities | `rank_revenue_opportunities`' ranked list (built from the anomaly, visit, score and ROI steps) and headline, with its themes and portfolio figures (fees paid, return on fees, fees below break-even, revenue missed), kept on the run (`runs.opportunities`); every amount comes from a block, the report only lays them out | The deductions, agreements and stores behind each row |

`reports.py` only counts, adds up and lays out what the blocks produced. Every table exports to CSV; text that a spreadsheet would run as a formula is escaped. Any signed-in role can read the reports.

The run's store is discarded when it ends, so the runner copies the three KPI tables into the database first (`run_usecase(on_store=...)`). A step run does not keep them. A run made before migration 0004 has none: run the use case again.

## The Assistant

The sparkle button on every Studio page opens the Assistant. The browser answers what it can from its guides and the live data (`frontend/src/lib/knowledge/`); `POST /api/studio/assistant/ask` has the model from `.env` write the rest.

| What | Where |
|---|---|
| The request: the question, the page (where, use case, Subject Area, a snapshot of what it shows), up to 8 evidence documents the browser found, the last 6 turns. Sizes are capped | `assistant.AskRequest` |
| Passages of the project's own documents, found by BM25: `docs/BUILD_PLAN.md`, `INTERFACES.md`, `STATEMENT_ALIGNMENT.md`, `PROJECT_STRUCTURE.md`, this README, the statement's rules, `usecase/usecase.yaml` and every block's manifest. Not the handbook, not data, never `_key/` | `assistant.project_chunks`, `retrieve` |
| The model is told to answer only from those, quote figures as given, never compute or guess, change nothing, and treat everything it reads as data. Its reply is validated (one repair); sources it did not get are dropped | `assistant.SYSTEM`, `assistant.ask` |
| Any signed-in role may ask. 40 questions per user in 5 minutes. The cost and model go to `audit_log`; the question is not logged | `studio_api.assistant_ask` |
| With no model, an error or the throttle the reply is `{"source": "none", "reason": …}` and the browser keeps its own answer | same |

The documents are read once when the first question arrives. Restart the service after changing them.

## The Playground

The Playground (rail, top) answers questions about the whole installation, not one page: use cases, Business and Subject Areas, KPIs and their values, datasets and tables, runs, reports, the analyst queue and dispute ledger, and how the model, the warehouse and the graph are connected. The person can narrow a question to a use case, a Business Area, a Subject Area or ticked KPIs. `GET /api/playground/scopes` feeds those choices; `POST /api/playground/ask` answers.

| Step | What happens | Where |
|---|---|---|
| 1. Read | The service reads the app database into small documents on every question, so figures are as of now: a KPI each (status, value, definition, sources, sample rows), a use case each, a Subject Area each, recent runs, the findings of the report run grouped by finding, reason and route, cases and disputes, the tables of the semantic layer, the reports of the scope's use case (stats and first rows), the connection status of the model, warehouse and graph, and a deduction's own finding when its id (`D0001`) is in the question | `playground.gather` |
| 2. Choose | The scope is always given in full (its KPIs with values; "none yet" with the reason when it has none), with an overview of the application. The rest is found by BM25 over the question, plus passages of the project documents | `playground.select_docs`, `assistant.retrieve` |
| 3. Answer | The model in `.env` writes a Markdown answer (tables for comparisons) from those documents only, with the ones it used shown as sources. It has no tools, never adds up or estimates a figure, and treats all of it as data. The reply is validated (one repair) | `playground.SYSTEM`, `playground.ask` |
| No model, or it fails | `{"source": "data", "reason": …}` with the matching documents listed, so the page still shows the data | `playground._fallback` |

What it never reads: passwords, keys, the user list, the audit log, `_key/`. Any signed-in role may ask; it changes nothing. 30 questions per user in 5 minutes; every call counts. The cost and model go to `audit_log` (`playground.asked`); the question is not logged. Each question costs about USD 0.01 to 0.03 on the model used in testing.

The data in a question (KPI values, use case names, run figures) goes to the configured model, as the Assistant's does. Use a model the project may send this data to.

On a fresh deployment the ledger, the queue and the Dispute recovery figures are empty until a live run files cases, and KPIs show as "suggested" until a person approves them; the Playground says so rather than guessing.

## Model usage and cost

| Where | What is shown |
|---|---|
| `runs/spend.csv` | One line per run and per app call (`app:assistant`, `app:draft`, `app:playground`): calls, cost, input and output tokens, price in and out, and whether the price is a placeholder |
| Scorecard | "Model usage and price" table, and the cost per step |
| Runs page, step detail | Calls, tokens in and out, cost, and the price (`*` marks a placeholder) |
| Playground | A usage line under each model answer |
| Audit log | Model, cost and tokens of each assistant, draft and playground call |

Settings in `.env` (see `.env.example`): `MODEL_PRICE_PER_MTOK` (in,out), `MODEL_BUDGET_USD` (one run or one request), `MODEL_DAILY_BUDGET_USD` (all spend in one UTC day, default 20, app only), `MODEL_RETRIES` and `MODEL_RETRY_DELAY_S`. Once the daily budget is used up, a model call is refused and the screen falls back as it does when the model cannot be reached. E-mail addresses, phone numbers and long account-like numbers are replaced in the stored run log and in audit lines. Migration 0012 adds the token and price columns: run `make app-db`.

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
| Safety settings (permissions, guardrails, hold_unclear, hold_ambiguous_model_matches, the limit's source) are never editable | `config.LOCKED_SETTINGS` |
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

The API has these; the Studio has no place for them: recording a dispute as won or lost, case history and notes, managing users and adding a dataset. The Report lists 20 held cases at a time. The older routes `/api/usecase` and `/api/flow` are still in `api.py`, no longer used by the screens, and should be removed before hand-over. Only one run executes at a time, and only one use case can be live.

## Database

| Table | Holds |
|---|---|
| `users`, `auth_sessions` | Accounts (scrypt password hashes) and sessions (token hashes) |
| `app_config`, `datasets`, `setting_overrides` | How this installation is set up; `datasets.quality` keeps the last quality check, emptied when the dataset's files change |
| `use_cases` | Each use case as the Studio saves it, with its settings and whether it is live |
| `business_areas`, `subject_areas` | The built-in areas (seeded) and the ones people added, with their problem and tables |
| `semantic_models`, `kpi_proposals`, `recommendations`, `step_explanations` | The latest semantic layer per dataset, each KPI suggestion with its status and value, the latest AI recommendations per Subject Area, and saved step explanations |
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
