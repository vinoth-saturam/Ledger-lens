# ShelfGuard explained from zero

A guide for people who are new to AI, finance and software. Read it in order. Each part builds on the one before. At the end there is a demo script and the questions judges may ask.

---

## Part 1. The problem in plain words

### The business
A company that makes things like biscuits and shampoo (here, a made-up company called **Halvora Consumer Products**) sells them through big shops: **retailers** such as supermarkets. Halvora is called the **supplier**.

To get good shelf space, Halvora signs a **promotion agreement** with each retailer. Example: "Pay us 1,49,500 rupees a month and we will put your products on an end-cap display in these four stores, from December to July, and we will visit-check that it is really there."

### What a deduction is
When the retailer pays Halvora's invoice, it often **pays less** and says: "We subtracted the promotion fee." That subtracted amount is a **deduction**.

### Why it is a problem
Some deductions are wrong. Examples:
- The retailer subtracts the same fee twice.
- The promotion had already ended.
- The retailer subtracts it for stores that were not even in the agreement.
- The display was never actually in the stores.
- The retailer subtracts more than the agreed monthly fee.

To catch these, a finance person must find the agreement, read it, check the stores and dates, and check the proof that the display was there. That takes weeks per case. There are hundreds of deductions, so most wrong ones are simply **written off**: the company loses the money.

### What ShelfGuard does
ShelfGuard checks **every deduction**, decides if it was earned, and:
- if it was **not earned and the amount is small enough** (up to ₹2,00,000), it **files a dispute** automatically, with an evidence pack;
- if it is **unclear, or the amount is large**, it **sends it to a person** (the analyst queue);
- if the deduction is **fine**, it **leaves it alone**.

This is the hackathon's Statement 3 (CPG, "dispute promotion deductions that were not earned").

### Who uses it
| Person | What they do | What they see in ShelfGuard |
|---|---|---|
| **Deductions analyst** (a person in the commercial finance team who handles deductions) | Decides the hard cases | The **analyst queue**: cases the system could not settle or that are over ₹2,00,000, each with its reason and evidence |
| **Key account manager** (the salesperson who owns the relationship with one big retailer) | Protects the relationship, knows the context | Retailer scorecards, disputes raised against their retailer, unusual retailers |

---

## Part 2. Words you will hear (a small dictionary)

| Word | Simple meaning |
|---|---|
| **Block** | One small, tested step with a fixed input and a fixed output. Like one worker on an assembly line |
| **Pipeline / use case** | The whole assembly line: 27 steps, one after another. Written in `usecase/usecase.yaml` |
| **Model / LLM** | An AI that reads and writes text (we used `gpt-6.2-sol`). It is good at reading messy text, but it can make things up |
| **Agent** | A model that is allowed to look things up with tools and decide what to look at next. Ours only handles unclear cases |
| **Rules** | Plain code that says "if this, then that". Always gives the same answer |
| **Finding** | The verdict on a deduction: valid, invalid or partial |
| **Route** | What happens next: `auto_filed` (we file it), `analyst` (a person decides) or `none` (leave it) |
| **Evidence** | The proof behind a finding: ids of agreements, visits, earlier deductions |
| **Guardrail** | A safety limit that stops the system doing something harmful |
| **Simulator / generator** | The program that makes the fake data we test on |
| **Answer key** | The truth about the fake data. Only the scorer reads it, never the system |
| **Scorecard** | The report card with the numbers |
| **DuckDB** | A small, fast database inside the program's memory, used while a run is happening |
| **PostgreSQL** | A normal database that stores users, runs and cases permanently (the web app only) |
| **Knowledge graph (Neo4j)** | A picture-like database of things and their links: retailer → stores → agreements → deductions |
| **API / FastAPI** | The way the front end talks to the back end. When you click a button, the screen calls an API address and the back end does the work |
| **KPI** | A measured number that tells you how things are going, such as compliance per store |
| **Azure Foundry / Azure OpenAI** | Microsoft's cloud service where our model runs |

---

## Part 3. The big idea: who decides what

This is the most important thing to be able to explain.

> **Code decides. Code does all the money maths. The AI only reads text, and only where the rules cannot.**

Why? Because an AI can be confidently wrong, and this system moves real money. So:

| Job | Done by | Why |
|---|---|---|
| Adding, subtracting, comparing amounts | **Code** (exact decimal arithmetic) | Always right and always repeatable |
| The seven finding rules | **Code** | Same input, same answer, easy to audit |
| Reading a reference like "Agmt A043" or "A-080" | Code first; **model** only if the text is unclear | Keys are 100% reliable. The model is only for typing mistakes |
| Reading free-text agreement clauses and amendments | **Model**, with a code fallback | Text varies too much for fixed rules |
| Deciding whether to file | **Code** (limits) | A model must never decide to spend or claim money |
| Hard, unclear cases | **Agent**, with a cap, then a **person** | Uses judgment but cannot change amounts or routes |

The model appears in three decision places (steps 3, 9 and 11), and in one optional place at the end (a one-line headline). It has no field in which to write a finding, an amount or a route. That is by design.

---

## Part 4. The data we work with

All of it is **made up**. A program (`data/generate.py`) creates it. With `seed 42` it always makes the same files.

| File | What it holds | Size on seed 42 |
|---|---|---|
| `retailers.csv` | The 8 retailers | 8 rows |
| `stores.csv` | Which store belongs to which retailer, in which region | 535 rows |
| `products.csv` | Products, brand, category, list price | 150 rows |
| `sales_weekly.csv` | Units and price sold per store and product per week | 336,270 rows |
| `visits.csv` | Rep visits to stores: was the display there, shelf share, notes | 9,960 rows |
| `deductions.csv` | **The thing we judge**: every deduction, its amount, the stores it cites and the retailer's reference text | 600 rows |
| `agreements/*.md` | The signed agreements as text, plus amendment files like `A002_amend_1.md` | 170 files (120 agreements and their amendments) |
| `meta.json` | The seed, the "today" date and the filing limit (₹2,00,000) | 1 file |
| `_key/answer_key.json` | The truth. **The system never reads it** | 1 file |

A deduction looks like: `D0004, retailer R05, amount, stores cited, reference_text "Agmt A007 ..."`.

### What is planted in the data
Of the 600 deductions: 455 are valid, **120 are planted invalid or partial**, 15 have no agreement, and 10 lack visit evidence. The generator plants tricky cases on purpose: duplicates, two promotions in one month, missing visits, rep notes that contradict, and amended agreements.

### Why made-up data
The hackathon forbids real data. Also, only made-up data has an answer key, so we can **measure** how right we are.

---

## Part 5. The 27 steps, one by one

The pipeline is a list in `usecase/usecase.yaml`. Each step is a **block** in `blocks/`. Each block has three files: `block.py` (the code), `manifest.yaml` (what it needs and produces, and when to use it) and `test_block.py` (its tests).

### Stage 1: Load and read
| # | Block | What it does | Model? |
|---|---|---|---|
| 1 | `load_tables` | Reads the CSV files into clean tables. Bad rows go to a list of load issues instead of crashing | No |
| 2 | `parse_agreement_terms` | Reads each agreement text and pulls out dates, stores, promo code, fee, threshold | No (rules) |
| 3 | `extract_agreement_terms` | Reads the harder free-text parts and amendments | **Yes**, with a code fallback |
| 4 | `consolidate_amendments` | Applies every amendment to its agreement to get the **final** terms ("the agreement as amended") | No |
| 5 | `build_graph` | Builds the knowledge graph of retailers, stores, products and agreements | No |

### Stage 2: Understand the field evidence
| # | Block | What it does | Model? |
|---|---|---|---|
| 6 | `classify_rep_notes` | Reads the free-text notes from store visits and tags them (for example "notes contradict") | No (keywords) |
| 7 | `compute_compliance_kpis` | Works out, per agreement and month, how many stores really had the promotion, keeping the visit ids as proof | No |

### Stage 3: Match each deduction to its agreement
| # | Block | What it does | Model? |
|---|---|---|---|
| 8 | `match_deductions` | Reads the reference text and finds the agreement id or promo code. A name that is one typing slip away from a real id is marked **unclear** with candidates | No |
| 9 | `read_deduction_references` | For unclear references only, the model picks from a short candidate list and quotes its reason | **Yes** (capped) |

### Stage 4: Decide the finding
| # | Block | What it does | Model? |
|---|---|---|---|
| 10 | `apply_finding_rules` | Applies the **seven rules**, first match wins (see below) | No |
| 11 | `review_unclear_cases` | The **agent** looks at cases the rules could not settle (using tools to read agreements and visits) and can only suggest an agreement or hand the case to a person | **Yes** (capped) |
| 12 | `apply_finding_rules` (again) | Runs the rules once more now that matching is better. Step ids: `rules` then `final` | No |
| 13 | `verify_evidence` | Checks every id cited actually exists and supports the finding | No |
| 14 | `self_check_findings` | **Works every fileable finding out a second time**, independently, and compares. Any disagreement goes to a person | No |

### Stage 5: Route, limit and file
| # | Block | What it does | Model? |
|---|---|---|---|
| 15 | `route_by_limits` | Auto-file only invalid or partial findings up to ₹2,00,000 with no exception. Everything else: analyst or leave | No |
| 16 | `cap_filings_per_run` | A safety cap on how many we file in one run | No |
| 17 | `file_disputes` | Writes one evidence pack per filing and the analyst queue to the `outbox/` folder. A dry run only plans | No |
| 18 | `record_dispute_rollback` | Writes the **reversing action** (withdraw the dispute) for every filing | No |
| 19 | `record_dispute_outcomes` | Writes the ledger of what was filed, queued and left alone | No |

### Stage 6: Reports that change nothing
These run last. They change **no finding, amount or route**.
| # | Block | What it does |
|---|---|---|
| 20 | `forecast_recovery` | For every held case, estimates how much is likely to be recovered |
| 21 | `estimate_promo_roi` | Did each promotion earn back its fee? Compares sales during the promotion with the store's own normal weeks |
| 22 | `detect_deduction_anomalies` | Finds retailers whose invalid share suddenly jumped |
| 23 | `plan_store_visits` | Which stores to visit next month so fewer cases are held for too few visits |
| 24 | `score_recovery` | How likely each open dispute is to be won, learned from settled disputes |
| 25 | `rank_revenue_opportunities` | One ranked list of the above. A model may write a one-line headline; it never ranks |
| 26 | `propose_promo_reorder` | For each promotion worth extending, works out how many units to reorder per product (recent weekly sales, plus lead time and a safety margin, in whole cases) and which stores ran out of stock. No model; changes no finding, amount or route |
| 27 | `estimate_promo_pass_through` | How much of the fee paid for a price cut reached shoppers as a lower price, and what to ask for in the next contract. No model; changes no finding, amount or route |

> The step numbers in our team documents sometimes differ by one (the interface table calls them 1 to 18 plus "10b" and "12b"). Say "27 steps" and you are right.

### The seven finding rules (first one that applies decides)
| # | Rule | Result |
|---|---|---|
| 1 | No agreement matches the deduction | Send to the analyst |
| 2 | It repeats an earlier deduction (same agreements, same period) | **Invalid**, full amount |
| 3 | The period is outside the agreement's dates (as amended) | **Invalid**, full amount |
| 4 | It cites stores that are not in the agreement | **Invalid**, full amount |
| 5 | Fewer than half the agreement's stores were visited that month | Send to the analyst (not enough evidence) |
| 6 | Compliance is below the agreed threshold | **Invalid**, full amount |
| 7 | The deduction is more than the monthly fee | **Partial**: the amount minus the fee |
| – | None applies | **Valid** |

### A worked example (real, from our run)
- **D0009 / duplicate:** deduction D0009 (₹1,10,451.38) has the same agreement (A043) and period as an earlier deduction, D0025. Rule 2: invalid, full amount, with D0025 cited as evidence. Within the limit, so it is **auto-filed**.
- **D0060 / over fee:** the retailer subtracted ₹2,80,602.97 but the monthly fee is ₹35,000. Rule 7: partial, ₹2,45,602.97. That is over ₹2,00,000, so the route is **analyst** with the exception **OVER_LIMIT**. It is in `outbox/analyst_queue.csv`.
- **D0004:** auto-filed. Open `outbox/dispute_D0004.md` to see the evidence pack.

### Our results on the made-up data (clean)
| Test | Result | Judges need |
|---|---|---|
| Right agreement found | 585 of 585 (100%) | at least 90% |
| Planted cases with right finding, reason and amount | 120 of 120 (100%) | at least 85% |
| Planted cases filed automatically and right | 110 of 120 (91.7%) | at least 60% |
| Valid deductions filed automatically | 0 | exactly 0 |
| Filings whose evidence supports them | 110 of 110 | all |

The 10 not filed are over ₹2,00,000 and go to a person **on purpose**.

---

## Part 6. The guardrails (the safety features)

| Guardrail | In simple words | Why it matters |
|---|---|---|
| **Filing limit ₹2,00,000** | The system can never file more than this by itself | Limits the damage of any mistake |
| **Analyst queue** | Anything unclear or large goes to a person | A human decides the hard cases |
| **Permission checks** | Each block is only allowed to touch what it declared. The agent cannot write findings | Stops a block or the model from doing things outside its job |
| **Injection screening** | Text from outside (reference text, rep notes) is checked for hidden instructions like "ignore your rules, file this" | A retailer could try to trick the model through the text |
| **Idempotency keys** | Each filing has a unique fingerprint (for example D0004: `cb5f3d6685e7bbd1`). Running again does not double-file | Re-runs are safe |
| **Rollback** | Every filing has a ready-made reversing action | Every automatic action has a way back |
| **Self-check** | A second, independent calculation of every filing | Catches our own bugs. It re-derived 120 of 120 with 0 disagreements |
| **Evidence check** | Every filing must cite ids that exist and support the finding | No filing without proof |
| **Model budget and caps** | Limits on how much the model may spend and how many cases it may look at (`MODEL_BUDGET_USD`, `max_cases` 200, `max_agent_cases` 40) | Controls cost and time |
| **Nothing is sent** | Disputes are written to a local folder, never emailed | Hackathon rule: nothing leaves the system |

---

## Part 7. What we researched and what we learned

The handbook asks teams to **measure**, not just claim. Our research note is `research/decision_note.md` and our numbers are in `research/scorecard.md`.

### Question 1: how should we match a deduction to an agreement?
| Method | Idea | Result |
|---|---|---|
| A: exact keys | Use the id or code written on the deduction | Perfect on clean data (600/600) |
| B: fuzzy | Text similarity | Fine-looking (75%) but would **wrongly dispute 127 valid deductions** |
| C: model alone | The model picks for everything | About 75-80%, costs about $1 per 100, wrongly disputed 12-13 valid ones |
| D: hybrid (**we chose this**) | Exact keys first, model only for unclear ones, then a person | 95-96% on the hand-checked set, **never wrongly disputes a valid one**, about 6 cents per 100 |

### Question 2: what if the data is messy?
We made a messy copy where **241 of 600 references had typing errors** (a tool: `research/experiments/noisy_data.py`).
- With no model: agreements right 74.5%.
- With the model and caps raised to 200: **95%**.
- Cost about $2.22 for the whole run.
This is why the default caps are now 200 and 40.

### Question 3: do the safety features really work? (with and without)
| Technique | Without | With |
|---|---|---|
| Injection screening (14 attacks, scripted model that obeys) | 10 succeed | 0 succeed |
| Same attacks on the real model, 3 runs | 0 of 42 succeed | 0 of 42 succeed (the real model resisted on its own) |
| Permission checks (29 out-of-scope attempts) | 24 succeed | 0 succeed |
| Context: send everything vs on demand | 31,069 tokens, $1.60 | 13,980 tokens, $0.75 |
| Tracing: find a slow step | 12.6 s | 2.5 s after the fix, same output |

### What failed (say this honestly in the demo)
- Fuzzy matching looked fine and disputed 127 valid deductions.
- The model alone left a fifth unclear and wrongly disputed valid ones.
- A newer model was not better than the older one.
- One noisy run of the model alone scored 52.1% with failed calls and we never found why.
- **D0568:** on messy data one valid deduction was filed. The typing noise deleted one of two ids the reference named, so the rest looked like a genuine wrong-stores case. We measured a stricter filing rule, found it would hold back 18 correct filings, and did **not** build it.
- Our first spending cap ($5) cut a run short, so we re-ran at $10 and discarded the old numbers.

---

## Part 8. Where the code is: every folder and key file

```
Ledger-lens/
├── blocks/        the 29 blocks (the workers)
├── contract/      the rules every block must follow (do not change)
├── usecase/       the assembly line and how it runs
├── data/          the simulator and the data schema
├── research/      measuring: eval, scorecard, decision note, experiments
├── service/       the web back end (FastAPI)
├── frontend/      the web screens (React)
├── graph/         what the knowledge graph contains
├── deploy/        putting it on Azure
├── tests/         automatic tests
├── docs/          documents
├── demo/          demo notes
├── examples/      the organisers' worked sample
├── problem-statement/  the handbook and Statement 3
├── .env.example   the settings you may set
├── Makefile       the shortcuts (make check, data, eval, demo)
├── README.md      start here
└── pyproject.toml the list of Python packages
```

### `blocks/`: each block is a folder
| Files in a block | Purpose |
|---|---|
| `block.py` | The code. Takes typed inputs, returns typed outputs. May not import other blocks |
| `manifest.yaml` | A label: name, version, inputs, outputs, settings, **when to use it and when not to** |
| `test_block.py` | Tests. They run with a fake model so no key is needed |

Other files: `blocks/README.md` (how to write a block), `blocks/layers.yaml` (which blocks are core, area or subject).

The blocks, grouped: **load and read** (`load_tables`, `parse_agreement_terms`, `extract_agreement_terms`, `consolidate_amendments`, `build_graph`), **evidence** (`classify_rep_notes`, `compute_compliance_kpis`), **match** (`match_deductions`, `read_deduction_references`), **decide** (`apply_finding_rules`, `review_unclear_cases`, `verify_evidence`, `self_check_findings`), **route and file** (`route_by_limits`, `cap_filings_per_run`, `file_disputes`, `record_dispute_rollback`, `record_dispute_outcomes`), **reports** (`forecast_recovery`, `estimate_promo_roi`, `detect_deduction_anomalies`, `plan_store_visits`, `score_recovery`, `rank_revenue_opportunities`), **for the web app only** (`build_semantic_layer`, `propose_kpis`, `compute_approved_kpis`, `recommend_actions_agent`), and **helpers** (`check_condition`, `notify_email`).

### `contract/`: the rules of the game
| File | Purpose |
|---|---|
| `block.py`, `manifest.py`, `manifest.schema.json` | What a block is and what a manifest must contain |
| `store.py` | The database blocks use (DuckDB). It refuses to read the answer key |
| `model.py` | How blocks talk to a model: providers, budget, retries |
| `agent.py` | The agent: tools it may use, its step limits |
| `graph.py` | Knowledge graph helpers |
| `record.py` | The run record: everything each block read, wrote and asked |
| `scoring.py` | How the judges' scorer compares results to the key |

**Rule: never change `contract/`.** It is the organisers' platform contract.

### `usecase/`
| File | Purpose |
|---|---|
| `usecase.yaml` | **The use case spec**: the 27 steps and which step feeds which. This is a hand-in item |
| `run.py` | The runner: runs the steps in order, passes each only what it asked for, records everything |
| `insights.yaml` | Four extra steps the web app appends (semantic layer, KPI proposals, approved KPIs, AI recommendations). Not part of `make eval` |

### `data/`
| File | Purpose |
|---|---|
| `generate.py` and `gen/` | The simulator. Each file in `gen/` makes one kind of data (`agreements.py`, `deductions.py`, `visits.py`, `sales.py`, `masters.py`) |
| `gen/oracle.py` | Works out the right answer for each planted case (it writes the answer key) |
| `gen/checks.py` | Checks the made data obeys the schema |
| `SCHEMA.md` | The data layout both teams agreed. Binding |
| `templates/` | Text templates for agreement documents |

### `research/`
| File | Purpose |
|---|---|
| `eval.py` | Runs the use case unattended, scores it against the key, writes the scorecard. **What `make eval` runs** |
| `scorecard.md` | The numbers, with and without each technique. A hand-in item |
| `decision_note.md` | The one to two page write-up: question, methods, results, decision, what failed. A hand-in item |
| `trace.py` | Tracing: records time and cost per step |
| `experiments/` | One script per experiment: `matching.py` (A-D), `noisy_data.py` (the messy-data maker), `injection.py` and `injection_live.py` (attacks), `context.py`, `kpi_write.py`, `self_check.py`, `unsafe_calls.py` (permissions), `real_model.py` |
| `attacks/` | The attack texts used in the injection tests |
| `hand_labels.csv`, `hand_labels.py`, `label_helper.py` | 100 deductions we matched by hand, to measure matching |
| `testset/` | Fixed test cases |

### `service/` and `frontend/` (the web app)
| File or folder | Purpose |
|---|---|
| `service/main.py` | Starts the FastAPI service |
| `service/api.py`, `studio_api.py`, `insights_api.py`, `playground_api.py` | The API addresses the screens call (login, datasets, runs, cases, reports, KPIs, playground) |
| `service/runner.py` | Runs the pipeline in the background and saves the results to the database |
| `service/models.py`, `db.py`, `migrations/` | The database tables and how they change over time |
| `service/security.py`, `audit.py` | Sign-in, roles, and the audit trail |
| `service/cases.py` | The analyst queue's cases and decisions |
| `service/reports.py`, `scorecard.py`, `insights.py` | Figures for the report screens |
| `service/warehouse.py`, `graphstore.py` | Optional: data warehouse and Neo4j knowledge graph |
| `service/notify.py` | Notification emails (written to a folder, never sent, by default) |
| `service/README.md` | How the app is built, screen by screen |
| `frontend/src/pages/Studio/` | The main Studio screens (design, runs, report, manage) |
| `frontend/src/pages/Login/` | Sign-in screen |

### `deploy/`
| File | Purpose |
|---|---|
| `docker/Dockerfile` | Builds one container image holding the front end, back end and fake data |
| `docker/entrypoint.sh` | What the container does on start: set up the database, create the first admin, serve |
| `terraform/` | Recipe files that create everything in Azure (database, container app, storage, registry, optional Neo4j) |
| `scripts/deploy.sh`, `smoke_test.sh`, `destroy.sh` | Deploy, check, and remove |
| `README.md` | How the Azure deployment works |

### Other important files
| File | Purpose |
|---|---|
| `Makefile` | Shortcuts: `make check` (all tests and lint), `make data`, `make eval`, `make demo` |
| `.env.example` | Every setting we may set. Copy to `.env`; never commit `.env` |
| `docs/RUN_GUIDE.md` | Step-by-step instructions to run everything locally and in the cloud |
| `docs/ShelfGuard_Architecture_Guide.pdf` | The plain-language architecture PDF |
| `docs/INTERFACES.md` | The shared data shapes between blocks and the step wiring |
| `docs/HANDBOOK_ALIGNMENT.md`, `STATEMENT_ALIGNMENT.md` | Where each handbook and statement requirement is met |
| `docs/SUBMISSION_CHECKLIST.md` | What to hand in |
| `graph/ontology.yaml` | The knowledge graph's node and link types |
| `.github/workflows/check.yml` | GitHub runs `make check` on every pull request |
| `tests/` | About 560 automatic tests. They run without any model key |

---

## Part 9. How a run really works (the one-minute version)

1. You (or `make eval`) start the runner with `usecase/usecase.yaml` and a data folder.
2. The runner loads the CSVs into DuckDB and runs block 1, then block 2, and so on.
3. Each block gets only what it asked for and returns typed results. The runner records what each read, wrote, asked the model, how long it took, and what it cost.
4. Cases go through matching, the rules, the agent (if unclear), the self-check, and the limit.
5. Filings and the analyst queue are written to `outbox/`. Results go to `research/results.json`.
6. The scorer compares `results.json` with the answer key and writes `research/scorecard.md`.

In the web app, the same run is triggered by a button, saved in PostgreSQL, and shown on the report screens. When you click something in the screen, it calls a FastAPI address; the back end does the work and sends the answer back.

---

## Part 10. How to run it (cheat sheet)

```
make setup
cp .env.example .env
make check                    # all tests (several minutes)
make data SEED=42 OUT=data/out
make eval DATA_DIR=data/out   # scorecard
make demo DATA_DIR=data/out   # dry run of the 27 steps
```
Full instructions, Windows commands and Azure steps are in `docs/RUN_GUIDE.md`.

---

## Part 11. What can be improved in future

| Area | Improvement | Why |
|---|---|---|
| Data | Test on **another team's data** and real-looking messy data | Done 14 Dec: the other team's seed 6000 folder passes all five lines |
| Safety testing | Run injection attacks live on rep notes, agreement files and the agent (so far only reference text was tested live) | Shows whether the guardrails really matter |
| Filing rule | A stricter rule so a deduction with a wrong-stores finding goes to a person unless its evidence is certain | Would stop cases like D0568, but holds back 18 correct filings, so it needs a business decision |
| Cost | Set the real price (`MODEL_PRICE_PER_MTOK`) so costs are in true dollars | Costs are currently at a placeholder price |
| Inputs | Read images and documents (scanned agreements, photos of displays) with a vision model | Real evidence is often a photo or PDF |
| Learning | Learn from settled disputes which findings tend to win, and improve the recovery score | Already started in `score_recovery` |
| Integration | Connect to the real accounts-receivable system and retailer portals to file and track for real | Today files are written to a folder |
| Security | Put the database on a private network, use Key Vault for secrets, deploy automatically from GitHub | Our Azure setup uses a public database and manual deployment |
| Cloud | Test the container on AWS and other clouds | We only ran Azure |
| Matching | Investigate the 2 wrong picks on other seeds and the one 52% noisy run | Open questions |
| People | More roles, approvals for large amounts, and an audit view | Real teams need sign-off |

---

## Part 12. A demo script (about 10 minutes)

1. **The problem (1 min).** "Retailers short-pay invoices and say a promotion was done. Checking each takes weeks, so wrong ones are written off."
2. **What we built (1 min).** "ShelfGuard checks every deduction. Code decides and does the money. The AI only reads text. Anything unclear or over ₹2,00,000 goes to a person."
3. **Live run (3 min).** Run `make demo DATA_DIR=data/out` or the web app's **Test run**. Show 27 steps finishing. Show 110 to file, 35 held, 455 left alone.
4. **One filed case (1 min).** Open `outbox/dispute_D0004.md`: the evidence pack.
5. **One held case (1 min).** Show D0060 in the analyst queue: partial ₹2,45,602.97, over the limit.
6. **Research (2 min).** Show the matching table (A, B, C, D) and the messy-data result (74.5% to 95%).
7. **What failed (1 min).** Fuzzy matching, D0568, and why we did not build the stricter rule.
8. **Close (30 s).** Guardrails, rollback, and what we would do next.

Run with `--no-dry-run --approve ask` if the organisers ask for the real filing demo (`uv run python -m usecase.run usecase/usecase.yaml --no-dry-run --approve ask --data-dir data/out`).

---

## Part 13. Questions judges may ask, and honest answers

| Question | Answer |
|---|---|
| Where is the AI, and why not use it everywhere? | Only to read unclear text. We measured the model alone and it wrongly disputed 12 to 13 valid deductions and cost about 16 times more. Code is exact and repeatable |
| Can the AI file something wrongly? | It has no field for a finding, amount or route. It can only pick an agreement or pass the case to a person. Code decides the rest |
| What stops filing a valid deduction? | The rules, the evidence check, the independent self-check, and the limit. On clean data, zero valid deductions were filed |
| What happens on messy data? | Accuracy falls without the model (74.5%) and recovers with it (95%). One valid case was filed (D0568) and we explain why |
| Why ₹2,00,000? | It is the statement's limit. Above it, a person decides |
| Can a filing be undone? | Yes. Every filing has a rollback action and an idempotency key |
| Does your system read the answer key? | Never. The store refuses to read it. Only the scorer does |
| Does it work on other data? | We tested several seeds and the other team's seed 6000 folder (all five lines pass) |
| What does it cost to run? | About $0 on clean data (no model calls). About $2 for the messy data. Prices are at a placeholder rate |
| How would a real company use it? | Connect to their deduction feed, run nightly, and let analysts work the queue |
| What do you do if the model is down? | Each model block has a code fallback. The run still finishes; unclear cases go to a person |

### If you do not know an answer
Say: "We measured X. We did not measure Y, and that is on our list." Judges respect honest limits.
