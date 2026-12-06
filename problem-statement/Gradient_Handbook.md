GRADIENT
·
ROIZOR
HACKATHON

Participant
handbook

13 teams of 8

5 to 11 December, alongside normal work

7 problem statements, one per vertical

Gradient is a 7-day hackathon that picks up where the 15-challenge agentic AI course ended. Each team takes
one real business problem from one industry and builds it as a working use case: a chain of small, tested blocks

that read data, ﬁnd what matters, decide, ask a person where needed, and act.

The blocks are what we keep. ROIzor runs every use case as a chain of blocks, and our goal is a library of tested
blocks that new use cases can be built from instead of written from scratch. The best blocks from this hackathon

go into that library. That is why the rules below ask for one shared block contract, measured results and clean
code: a block that only works in a demo can't be reused.

Read this handbook once end to end, then your statement page. Words you may not know are in the glossary at

the end.

1.
The
seven
problem
statements

Each statement starts from a larger agent idea for that industry. Your statement is the core of that idea, sized for
seven days; its other abilities are listed on your statement page as optional extensions. At most two teams work

on each statement. They work separately, and we compare their results.

# Vertical

1 Retail

Problem
statement

Use
case
type

Recover margin from stuck stock

Decision Intelligence

2 Retail
Banking

Pre-approve home loan oﬀers for existing customers

Decision Intelligence

3 CPG
(Consumer
Packaged
Goods)

Dispute promotion deductions that were not earned

Process Automation

4 Manufacturing

Switch to a substitute part without scrap or stoppage

Process Optimization

5 Logistics
(contract
logistics,
3PL)

Bill the extra work the contract already allows

Process Automation

6 Healthcare
(clinical
trials)

Stress-test a trial's eligibility rules before launch

Analytics Automation

7 Media
and
Entertainment

Launch a themed channel from the archive

Decision Intelligence

Use
case
type What
it
does

What
your
use
case
must
have

Statements

Analytics
Automation

Analyses, monitors and explains. Changes
nothing.

A reviewer step before the report goes out,
and a step and cost budget for the agent.

6

Decision

Recommends; a person approves before

An approval step before every write.

1, 2, 7

Intelligence

anything is written.

Process
Automation

Runs a deﬁned action with no one
watching, within limits.

The limits on your statement page, and a
queue for exceptions.

Process
Optimization

Tunes a process setting towards a KPI
target with no one watching, and keeps or
rolls back each change.

The limits on your statement page, a record
of every change, and rollback. Statement 4
also has an approval step.

3, 5

4

2.
The
seven
days

Gradient runs from Saturday 5 December to Friday 11 December. Everything is handed in by the cut-oﬀ on 11
December; demo day comes after that, on a date announced in the hackathon channel. The cut-oﬀ time for
each day and for the hand-in is announced there too.

Day

What
should
be
done
by
the
end
of
the
day

1 (Sat 5
Dec)

Statement and handbook read by everyone. Everyone has run the sample project.  data/SCHEMA.md  agreed
with the other team on your statement. The generator produces every table and the answer key:  make data
works.

2 (Sun 6
Dec)

Generated documents (agreements, contracts, protocols, the policy; for statement 4, the spec_text templates) in
place. Hand-labelled set done. Block design agreed within the team: which blocks, and what each takes and
returns. The simplest version of every stage runs.

3 (Mon
7 Dec)

make eval  writes a ﬁrst  results.json  and scorecard.  make demo  runs end to end. At least one block
passes the contract test. Mid-point
check.

4 (Tue 8
Dec)

The agent, the approval step or limits, and your chosen techniques in place.

5 (Wed

Each technique measured with and without it. The cases on your statement page handled.

9 Dec)

6 (Thu
10 Dec)

7 (Fri 11
Dec)

Final evaluation on fresh seeds. Decision note and use case spec drafted.

Decision note ﬁnished, video recorded, a fresh-copy run of every  make  command. Hand-in:
repo
tagged
final
by
the
cut-oﬀ.

Nothing changes after the  final  tag: you demo from it.

3.
Getting
started

Every team gets the same starter repo from Bitbucket:  bitbucket.org/saturam/gradient_starter_repo . It is

the template for your work. One member clones it, points it at your team's own repository and pushes ( git
remote set-url origin <your team's repo> , then  git push -u origin main ); everyone else clones your
team's repository. Never push to the starter repo. If the starter is ﬁxed during the week, the hackathon channel
says so; take the ﬁx with  git pull https://bitbucket.org/saturam/gradient_starter_repo.git main . It

contains no ROIzor code, but its block contract mirrors ROIzor's, so a ﬁnished block plugs into ROIzor through
one adapter on our side instead of a rewrite. Its  README.md  explains each piece in more detail.

1.  make setup  creates the environment. You need Python 3.11 or later, and  uv . No model key is needed to

start: with  MODEL_PROVIDER  empty, everything runs oﬄine.

2.  make sample-data ,  make sample-demo  and  make sample-eval  run the worked sample project (section 12).

Read its blocks before you write your own.

3. Write your generator, design your blocks, and start.

Folder

contract/

blocks/

data/

What
goes
there

The block interface, manifest format, model interface, agent loop helper, graph, data

store, run record and scoring helpers. Don't change it; tell your mentor if you think it is
wrong.

One folder per block:  block.py ,  manifest.yaml ,  test_block.py .

generate.py  (your generator),  SCHEMA.md  (the agreed layout),  templates/
(committed text templates and documents). Generated data goes to  data/out/  and is
not committed.

Folder

graph/

usecase/

research/

What
goes
there

Your business model as a knowledge graph: entities, relationships, KPI deﬁnitions. The
judges' data has only the ﬁles your statement lists, so build the graph from those ﬁles (a
block can do it) rather than relying on a  graph.json  in the data folder.

usecase.yaml : the chain of blocks with its settings, and a  results:  entry naming the
outputs that become  results.json . The runner executes it, in dry run by default.

eval.py , the hand-labelled set,  results.json ,  scorecard.md  and the decision
note.

demo/

Anything you like: a UI, a notebook, a framework. This folder is not plugged into ROIzor.

examples/sample_reviews/

The worked sample project.

Command

What
it
does

make check

Format, lint, type checks, tests, contract and manifest checks.

make data SEED=n

Runs your generator.

Must
work

from

Day 1,

always on
main

End of day 1

OUT=dir

make eval

DATA_DIR=dir

make demo

DATA_DIR=dir

Runs your use case with no one watching, writes  research/results.json ,
scores it against the answer key, and writes  research/scorecard.md .

Day 3

Runs the use case as a dry run and prints its summary. Approval steps are shown
as pending.

Day 3

4.
Blocks
and
the
block
contract

1. One function per block, with typed input, output and settings, and a manifest that says what the block does,

when to use it and when not to, what data it needs, what it changes, and whether it needs approval.

2. A block never connects to anything itself. The data store, graph, model and outbox are handed in, so ROIzor

can hand in its own.

3. Settings come in as input and are never hard-coded. Blocks don't import each other; the use case spec links
them. A block's folder may hold its own helper modules. Code two blocks both need is copied into each, or

the two stages become one block, with the reason in the decision note.

4. Every block has a dry-run mode and returns a record of what it did: reads, writes, model calls, cost and

decisions.

5. Every block has tests that check its behaviour, not only that it runs. Tests must pass with no model key; the

repo has a scripted fake model for this.

The contract test enforces rules 2 and 3. It fails if a block imports a database, HTTP or model client, reads

environment variables, or imports another block.

Designing
the
blocks
is
your
job. Your statement page lists the stages; it does not tell you how to split them
into blocks. Look at how the sample project does it. A good block does one job that another use case could also

need, such as reading a contract, matching records or checking evidence. Write the manifest well: ROIzor's use
case builder will later read it to choose blocks.

Libraries: inside blocks, any Python library is ﬁne except agent frameworks and clients for databases, the
network or model providers. Local embedding models, fuzzy matching and vector indexes are ﬁne. A hosted
embedding or reranking service goes through a model adapter in  contract/  and is handed in.

5.
Data
and
results:
the
shared
format

Every team generates its own made-up data, and the judges run each team's system on data it has not seen.
That only works if everyone uses the same format.

5.1
The
data
folder

DATA_DIR/<table>.csv : UTF-8, header row, comma-separated. Dates are  YYYY-MM-DD ; weeks are the
Monday's date; months are  YYYY-MM . Lists inside a cell are pipe-separated ( a|b|c ). Booleans are  true  or

false . An empty cell means no value.

Documents go in  DATA_DIR/<folder>/*.md , as your statement page names them.

DATA_DIR/meta.json  =  {"statement": n, "seed": n, "as_of_date": "YYYY-MM-DD", "params": {...}} .

as_of_date  is "today" for the system.  params  holds the ﬁxed settings from your statement page. Your
system may read  meta.json .

DATA_DIR/_key/answer_key.json  is the answer key. Your system must never read  _key/ ; the data store

refuses to, and the judges remove it before running your system.

5.2
Generator
rules

make data SEED=n OUT=dir  recreates everything from the seed. No hand-edited data ﬁles.

Sizes on your statement page are minimums. Planted counts are exact. The tagged cases under "Cases it
must handle" are extra, unless they ﬁt one of the planted groups.

Rows that are not planted are generated so they need no action; the generator checks this. Any action your
system takes on them counts as a false positive.

Documents are built by the generator from structured terms, using a committed pool in  data/templates/ :
templates, or text a model wrote once. A diﬀerent seed must give diﬀerent documents. Never call a model
during  make data . The generator checks that each document still states the terms in the answer key.

The two teams on a statement write the agreed layout into  data/SCHEMA.md  on day 1, the same ﬁle in both
repos: the binding columns, any extra columns both will produce, every value list, and the things your
statement page asks you to agree there. Your mentor settles any disagreement. Share only the layout: never

generated data, answer keys or seeds.

If
your
statement
leaves
a
rule
open (a rounding, a tie-break, a format), don't guess on your own: agree it
with the other team in  data/SCHEMA.md  and tell your mentor. Once your mentor signs it oﬀ, the judges score

with it. Anything the statement page ﬁxes can't be changed this way.

Made-up data only: no customer, client, patient or employee data, no real people, and nothing copied from
copyrighted sources.

5.3
The
answer
key
and
your
results

answer_key.json  =  {"statement": n, "seed": n, "records": {"<record_type>": [ {...} ]}} , with the
record types and ﬁelds on your statement page.

research/results.json  =  {"statement": n, "records": {"<record_type>": [ {...} ]}, "cost_usd": x,

"runtime_s": x, "model_calls": n, "complete": true, "errors": []} , with the record types and ﬁelds
under "What your system outputs". If a step fails, the runner still writes the records the earlier steps produced,
sets  "complete": false  and lists the errors, so one failure doesn't zero your result. The runner writes it from the

results:  entry in  usecase.yaml . Each record carries  "evidence": [{"source": "<table or file>", "id": "
<row id or clause>", "quote": "<text, or null>"}] . A citation counts only if that id exists in the data and
supports the record. For a table with no single id column, the id is its key columns joined with  | , for example

2026-11-02|S01|P007 .

Matching. The judges pair your records with the answer key on the id ﬁelds your statement page names under
"How the judges pair your records". List ﬁelds are compared as sets, so order doesn't matter. Put the same id

ﬁelds in  ID_FIELDS  in your  research/eval.py .

5.4
The
hand-labelled
set

A label made by your generator can be wrong. Your statement page says what to label by hand (usually 100
items). Label blind: the labeller doesn't see the generator's answer. Record both labels. Where they disagree,
ﬁnd out which is wrong and ﬁx the generator or the template. Report the disagreement rate in the decision note.
The pass test is scored against the answer key; report your research results on both the hand-labelled set and

the answer key.

6.
How
results
are
judged

One
scorer
per
statement,
run
by
the
judges. It reads  results.json  and the answer key and computes
the pass test exactly as your statement page deﬁnes it. Your own  research/eval.py  should compute the

same numbers, so you know where you stand. If the two diﬀer, the judges' numbers count.

Data
you
haven't
seen. The judges generate fresh data, with seeds that are in neither repo, from both teams'
generators on your statement. They run your system on both and average the results. Where a statement has

one team, the judges use that team's generator with their own seeds.

Generators
are
checked
at
the
mid-point. Your mentor checks that your generator meets the sizes and
planted counts, that rows that are not planted need no action, that documents change with the seed, and that

it runs in under 10 minutes.

A
trial
on
the
other
team's
data. Scoring well on your own data proves little, because the same people wrote
the data and the system. At the mid-point, the mentor gives each team one data folder, with its answer key,
generated by the other team on the same statement (or by the mentor, where a statement has one team). Run

make eval  on it and ﬁx what breaks. The judges still use fresh seeds, so this doesn't leak the ﬁnal data.

No
one
is
watching
during
eval.  make eval  needs no human input and writes nothing to the outbox. Where
your use case asks for approval, the results are what would be put in front of the approver. When  _key/  is

missing,  make eval  must still write  results.json  and skip the scoring; that is how the judges run it.

Models. The judges run with their own model access. Model replies vary a little between runs, so leave some
margin above each pass-test threshold. The adapters leave temperature at the provider's default (Claude

Sonnet 5.5 rejects other values), so run a model-based comparison 2 or 3 times and report the spread. A full
make eval  should take under 30 minutes.

Use
the
agent
where
rules
can't
decide. An agent case costs real time and money: in our trial runs, 25
seconds to a minute and $0.05 to $0.10 per case with Claude Sonnet 5.5. An agent on every one of hundreds
of records would take hours. Let rules and plain code settle the clear cases, and send only the unclear ones
to the agent, with a cap on how many it takes per run. When a model call fails or times out, fall back to the

rules or route the case to a person; the run must not stop. Report in your scorecard how many cases hit the
budget or step cap, because a capped case quietly falls back.

Answer-key
errors. If you think a judge data set has a wrong label, tell your mentor within 24 hours of seeing
the results, with the record ids.

7.
AI
techniques

We name each technique by the course challenge that taught it. Every technique has to show its eﬀect in
numbers, so nobody adds technology for show.

Required
of
every
team
(pass
or
fail)

Structured output that is validated, and repaired when it fails (challenge 3).

A labelled test set, with at least two methods compared on it: your statement's research question (challenge
5).

An agent loop with tools and stop conditions, used for at least the stage under "Where judgement is needed".

Write it yourselves or use the repo's helper (challenges 6 and 7).

The knowledge graph, used by the agent through a tool, and the three data layers: raw, clean and KPI.

What your use case type must have (section 1): an approval step, limits, or a reviewer step (challenge 11).

A scorecard that  make eval  writes (challenge 13).

Pick
at
least
two
more.
Each
one
you
prove
scores,
up
to
four

Technique

Challenge An
example
of
a
number
that
shows
it

Hybrid search with reranking

Tools served over MCP

Context management and long-term memory

Permissions and hooks around tool calls

Durable workﬂow that survives a restart

Orchestrator with subagents

Tracing with cost and latency per step

Prompt-injection tests and guardrails

A small model for simple steps and a large one
for hard steps

How
techniques
count:

5

8

9

10

11

12

13

14

15

Accuracy of a step that searches text, with and without it

The same tools reused by a second client with no code
change; tool-call errors

Accuracy or cost on long inputs; a lesson remembered
between runs

Unsafe or out-of-limit calls blocked, out of a set of attempts

Steps and cost repeated after a forced crash, with and
without it

Accuracy, cost or time against a single agent

A cost or speed problem found through traces, and the
number after ﬁxing it

Injection attempts that succeed, out of a test set, with and
without guardrails

Cost and accuracy for each split, chosen by evals

A technique counts only if your scorecard shows a measured result with and without it, on a pass-test
number, cost, speed, or a robustness test like the examples. Report the result honestly, even if it went the
wrong way: that still counts.

Something your statement already requires (for example, the injection case, or search over a policy) counts
only if you go beyond it: a test set of attacks, or reranking.

Your research comparison is not a technique, and each technique counts once.

8.
General
rules

Actions
never
leave
your
machine. Emails, orders, invoices and oﬀers are written to the outbox folder, never
sent.  make eval  and  make demo  are dry runs: they build the clean and KPI tables as usual (the data store
lives only for the run), but write nothing to the outbox and leave approvals pending.

Models: only through the repo's model interface. Cloud ops sends each participant connection details for
Claude Sonnet 5.5 (on AWS Bedrock) and GPT-6.2-Sol (on Azure AI), and a usage allowance. Put them in
.env  as  .env.example  shows, and set the model's price so cost per run is right. Never commit keys or the

credentials ﬁle. Report the cost per run. Each run adds a line to  runs/spend.csv , so you can see your total
spend.

Agent
frameworks: none inside blocks. Frameworks are ﬁne in  demo/ .

Code
standards: typed Python, format and lint checks, type checks, tests for every block, the contract test
and the manifest check. All of these run in  make check , which must pass on the main branch.

AI
coding
tools: allowed, but every member must be able to explain the code they merge.

Everyone
builds: each member writes at least one block, test or evaluation change. Judges may ask any
member to walk through their part.

No
secrets
in
the
repo: keys go in  .env , which git ignores. Never put them in code, data or notes.

9.
Mid-point
check
(day
3,
Monday
7
December)

15 minutes per team with your mentor. Show:

your generator, checked as in section 6

the answer key

the hand-labelled set, with its disagreement rate

a ﬁrst  results.json  and scorecard, and the result on the other team's data folder (section 6)

one block passing the contract test

The check is not scored. It exists to catch teams that are stuck while there is still time.

10.
Hand-in
(11
December)
and
demo
day

Hand-in

The hackathon channel announces where to share the repo and upload the video.

The repo, tagged  final .  make check ,  make data ,  make eval  and  make demo  must run on a fresh copy,

with only the variables listed in  .env.example  set.

The decision note ( research/decision_note.md , one to two pages): the question, the methods tried, the
measured results, the decision, and what failed.

The use case spec ( usecase/usecase.yaml ).

The scorecard, with the with-and-without numbers for each technique you claim.

A ﬁve-minute recorded video, for anyone who misses the live demo.

Live
demo:
10
minutes,
plus
5
for
questions

Run from the  final  tag:

1. The problem, in one minute.

2. The use case running end to end. Show the approval step or the limits working: run it with  --no-dry-run --

approve ask  (see the README), so it asks on the terminal and writes to the local outbox. For Process
Automation, show one case ﬁled automatically and one sent to the exception queue, and why.

3. The research result: the methods compared and the numbers.

4. One case where it failed, and what you did about it.

Judges may put questions to any team member. Two panels run in parallel with the same rubric. Both teams on a
statement present to the same panel.

11.
Scoring

Gate
(pass
or
fail
before
scoring),
checked
on
your
own
data:

make check  passes.

make eval  and  make demo  run end to end.

Every required technique is present.

At least two listed techniques are proven with and without.

Only made-up data is in the repo.

If your system fails on the judges' data, that aﬀects Result only.

Criterion

Points Strong

Partial

Weak

Reusable
in
ROIzor

30

25 to 30: blocks split so each does one
reusable job; every block follows the

12 to 24: contract
followed, but thin

contract; someone else could choose a
block from its manifest without reading the
code; nothing hard-wired; tests check

manifests, some hard-
wired values, or blocks
tied to your own data.

behaviour.

0 to 11: logic in one big
script; blocks call each

other or connect to
things themselves.

Research

25

20 to 25: a realistic, hard test set; a fair
comparison on the same data; a decision

10 to 19: a comparison
was made, but on a small

0 to 9: no real
comparison.

Agentic

engineering

Result

20

15

that follows the numbers; failures reported
honestly.

or easy set, or the
decision isn't tied to the

numbers.

4 points for each listed technique proven with and without it, up to four (16), plus up to 4 for how
well the agent checks its own work and knows when to stop or ask.

12 to 15: meets every pass-test line on the
judges' data, and handles most of the

tagged cases.

6 to 11: meets some lines. 0 to 5: misses most

lines, or doesn't run on

the judges' data.

0 to 3: slides instead of
software.

Demo
and

10

team

8 to 10: a clear live run; every member can
answer for the work.

4 to 7: the run needed
help, or only some
members could answer.

Judges score one submission together ﬁrst so their marks line up. Besides the overall winner, there are two
awards. Best research goes to the highest Research score. Most reusable block is chosen by a ROIzor engineer

who reads only the manifests and tests.

12.
Sample
project:
spot
product
problems
from
customer
reviews

This worked example shows the pieces above on one simple use case. It is in the starter repo under
examples/sample_reviews/  and runs oﬄine with no model key. It is shown to all teams, assigned to none, and

overlaps none of the seven statements.

The
problem
(Analytics
Automation): customers write hundreds of reviews a week, and a category manager
only notices a faulty product after its sales drop.

Data
it
generates: 60 products from 12 suppliers, and about 1,500 reviews over 4 weeks. Two faulty products
from the same supplier get rising complaints. Two decoys are not product problems: a spike in delivery
complaints, and steady complaints about price. The answer key holds the true theme of every review (record

type  reviews ) and which products have a problem (record type  products ).

Blocks:

read reviews

tag each review with one of 8 themes

link it to the product

ﬂag products with a rising complaint rate

check the evidence

write the weekly summary to the outbox

Research
question: keyword rules or a model with a ﬁxed theme list?

Method

Theme
agreement
with
the
answer
key

Cost
per
run

Keyword rules (oﬄine)

91.8%

$0.00

Model with a ﬁxed theme list

about 98% (illustrative, not measured)

about $1 to $2 (illustrative)

Decision: the sample keeps keyword rules as the default, because the evidence check still conﬁrms both faulty
products and neither decoy on every seed tried. It expects the model to earn its cost in the evidence step, where
its quotes are what the manager reads. The decision note in the repo gives the full reasoning and what failed.

Agentic
part: the evidence-check agent reads the reviews behind each ﬂag. It uses the graph to see whether the
complaint is about the product or the delivery, and whether other products from the same supplier have the
same problem. It quotes reviews, and drops a ﬂag when the evidence is weak. With no model key it falls back to

a rule-based check, so the sample runs anywhere.

Pass
test: both faulty products are conﬁrmed, nothing else is called a product problem, and every conﬁrmed
problem quotes a review.

The sample does not include the optional techniques from section 7. Those are yours to add and measure.

13.
Questions
people
ask

Can
we
add
or
merge
stages? Yes, if the decision note explains why. The pass test and output format stay the
same.

A
stage
the
pass
test
doesn't
measure: it must still exist and run, but it can be simple. Spend your time on
what is scored.

What
if
the
agent
isn't
ﬁnished? A chain that runs end to end, with honest numbers, scores better than a
broken agent. The agent loop must still exist and handle the "Where judgement is needed" stage, because it is
part of the gate.

Do
optional
extensions
score? Only through the criteria above, and only after your own evaluation meets the
pass test. Finish the core ﬁrst.

Can
we
use
another
model
provider? Yes, through the repo's model interface and within your spending limit.

Can
we
look
at
the
other
team's
data? No. Agree the layout in  data/SCHEMA.md , and nothing else. The one
exception is the data folder your mentor hands you at the mid-point (section 6).

Do
our
blocks
need
to
work
without
a
model? Your tests do: use the repo's fake model. An oﬄine fallback like
the sample's is optional.

14.
Glossary

Term

Block

Meaning

One small function that does one job in a use case, with typed input and output.

Manifest

A block's description ﬁle: what it does, when to use it, what it needs and changes.

Contract test

The test that checks every block follows the block contract.

Use case spec

usecase.yaml : which blocks run, in what order, with which settings.

Raw, clean and
KPI layers

Raw is data as generated. Clean is checked and joined. KPI holds the business measures computed
from clean data.

Knowledge graph

The business entities and how they relate (for example store, region, product), which the agent can

query.

Dry run

Runs everything, including the run's own clean and KPI tables, but nothing leaves the run: no outbox

ﬁles, approvals left pending. The run record shows what would have been written.

Outbox

The folder where outgoing messages, orders and reports are written instead of being sent.

Planted case

A problem your generator puts into the data on purpose, with its right answer in the answer key.

Answer key

The right answers for the planted cases and labelled items, which only the scorer reads.

Hand-labelled set

Items your team labels by hand, blind, to check the generator's labels.

Scorecard

The report  make eval  writes: your pass-test numbers, cost and technique comparisons.

Decision note

One to two pages on your research: question, methods, numbers, decision and what failed.

With and without

The same evaluation run twice, once with a technique and once without, to show what it changes.

Approval step

A point where the use case stops until a person approves.

Limits

Rules that let an action run with no one watching only below a set size or risk; everything else goes to
a person.

Rollback

Undoing a change the use case made, using its record.

Weeks of cover

Stock on hand divided by expected weekly sales (retail).

Sell-through

The share of available stock that sold in a period (retail).

Debt-to-income

Monthly debt payments divided by monthly income (banking).

Deduction

An amount a retailer subtracts from a brand's invoice, for example for a promotion (CPG).

3PL

A company that runs warehouses and transport for other businesses (logistics).

Bill of materials

The parts list of a product, often several levels deep (manufacturing).

Eligibility criteria

The rules that decide which patients can join a clinical trial (healthcare).

FAST channel

A free, ad-supported streaming TV channel (media).

